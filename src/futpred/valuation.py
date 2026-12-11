"""Valor futpred: valor de mercado estimado a partir do que o atleta joga.

Duas peças, combinadas pela incerteza de cada uma:

1. **Modelo** (hedônico): log(valor) ~ idade, posição, altura, força do clube e o que o
   atleta jogou nos últimos 12 meses (minutos, % dos minutos do time, titularidades, gols e
   assistências por 90'). Treinado nos valores do Transfermarkt, só em datas em que temos
   a participação por jogo do clube (silver.player_appearance).
2. **Âncora**: último valor conhecido do Transfermarkt. Ótimo logo depois de publicado,
   envelhece com o tempo. A variância do erro da âncora cresce com a idade do valor
   (medida no próprio histórico: var = a + b·dias).

    log(valor futpred) = w·log(âncora) + (1 − w)·log(modelo),   w = σ²_modelo / (σ²_modelo + σ²_âncora(dias))

Sem âncora, vale o modelo. Com dados novos de jogos (API-Football) e sem valor novo do
Transfermarkt, o peso migra sozinho para o modelo.

Saídas: gold.player_value (um valor por atleta de clube do Brasileirão) e
gold.player_value_model (métricas do modelo). No site: análises derivadas com crédito
(KAN-72); o valor futpred é nosso.

    python -m futpred.valuation
"""
from __future__ import annotations

import argparse
from datetime import date

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

COMPETITION = "BRA_A"
WINDOW_DAYS = 365
MIN_COVERAGE = 10           # jogos do clube com participação na janela para a linha valer no treino
MAX_PAIR_GAP = 3 * 365      # pares de valores usados para medir o envelhecimento da âncora

# posição do Transfermarkt -> 7 vagas do fantasy
POS_GROUP = {
    "Goalkeeper": "GOL", "Right-Back": "LAT", "Left-Back": "LAT", "Centre-Back": "ZAG",
    "Defensive Midfield": "VOL", "Central Midfield": "MEI", "Attacking Midfield": "MEI",
    "Left Midfield": "MEI", "Right Midfield": "MEI", "Left Winger": "PON",
    "Right Winger": "PON", "Centre-Forward": "ATA", "Second Striker": "ATA",
}
POSITIONS = ["GOL", "LAT", "ZAG", "VOL", "MEI", "PON", "ATA"]
NUM = ["idade", "altura", "ppg_clube", "minutos", "pct_minutos", "titular", "relacionado",
       "gols90", "assist90"]


def features(con: duckdb.DuckDBPyConnection, points: pd.DataFrame,
             competition_key: str = COMPETITION) -> pd.DataFrame:
    """points: player_id, d (data), team_id. Devolve as variáveis do modelo naquela data,
    olhando só para o passado (jogos antes de d)."""
    con.register("tmp_points", points[["player_id", "d", "team_id"]])
    df = con.execute(f"""
        WITH pts AS (SELECT player_id, CAST(d AS DATE) d, team_id FROM tmp_points),
        tj AS (  -- pontos por jogo de cada time
            SELECT home_team_id team_id, kickoff_utc::DATE dj,
                   CASE WHEN home_goals > away_goals THEN 3 WHEN home_goals = away_goals THEN 1 ELSE 0 END pts
            FROM silver.match WHERE competition_key = '{competition_key}' AND home_goals IS NOT NULL
            UNION ALL
            SELECT away_team_id, kickoff_utc::DATE,
                   CASE WHEN away_goals > home_goals THEN 3 WHEN home_goals = away_goals THEN 1 ELSE 0 END
            FROM silver.match WHERE competition_key = '{competition_key}' AND home_goals IS NOT NULL
        ),
        ppg AS (
            SELECT p.player_id, p.d, avg(x.pts) ppg_clube FROM pts p,
            LATERAL (SELECT pts FROM tj WHERE tj.team_id = p.team_id AND tj.dj < p.d
                     ORDER BY tj.dj DESC LIMIT 38) x
            GROUP BY ALL
        ),
        cob AS (  -- jogos do clube com participação registrada na janela
            SELECT p.player_id, p.d, count(DISTINCT a.match_id) cobertura FROM pts p
            JOIN silver.player_appearance a ON a.team_id = p.team_id
             AND a.match_date < p.d AND a.match_date >= p.d - INTERVAL {WINDOW_DAYS} DAY
            GROUP BY ALL
        ),
        jog AS (
            SELECT p.player_id, p.d, sum(a.minutes) minutos, sum(a.is_starter::INT) titular,
                   count(*) relacionado, sum(a.goals) gols, sum(a.assists) assist
            FROM pts p JOIN silver.player_appearance a ON a.player_id = p.player_id
             AND a.match_date < p.d AND a.match_date >= p.d - INTERVAL {WINDOW_DAYS} DAY
            GROUP BY ALL
        )
        SELECT p.player_id, p.d, p.team_id,
               date_diff('day', pl.birth_date, p.d) / 365.25 AS idade,
               pl.position_main, pl.height_cm AS altura,
               ppg.ppg_clube, coalesce(cob.cobertura, 0) cobertura,
               coalesce(jog.minutos, 0) minutos, coalesce(jog.titular, 0) titular,
               coalesce(jog.relacionado, 0) relacionado, coalesce(jog.gols, 0) gols,
               coalesce(jog.assist, 0) assist
        FROM pts p JOIN silver.player pl USING (player_id)
        LEFT JOIN ppg USING (player_id, d) LEFT JOIN cob USING (player_id, d)
        LEFT JOIN jog USING (player_id, d)
    """).df()
    con.unregister("tmp_points")
    df["posicao"] = df.position_main.map(POS_GROUP)
    df["pct_minutos"] = df.minutos / np.maximum(df.cobertura * 90, 1)
    df["gols90"] = df.gols / np.maximum(df.minutos, 90) * 90
    df["assist90"] = df.assist / np.maximum(df.minutos, 90) * 90
    return df


def _matrix(df: pd.DataFrame) -> pd.DataFrame:
    X = df[NUM].astype(float).copy()
    for p in POSITIONS:
        X["pos_" + p] = (df.posicao == p).astype(float)
    return X


def _model() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05,
                                         min_samples_leaf=30, random_state=0)


def training_set(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    snaps = con.execute("""
        SELECT player_id, snapshot_date d, team_id, market_value_eur v
        FROM silver.player_snapshot
        WHERE source = 'transfermarkt' AND market_value_eur > 0 AND team_id NOT LIKE 'tm:%'
    """).df()
    df = features(con, snaps).merge(snaps[["player_id", "d", "v"]].assign(d=lambda x: pd.to_datetime(x.d)),
                                    on=["player_id", "d"])
    return df[(df.cobertura >= MIN_COVERAGE) & df.posicao.notna() & df.idade.notna()]


def anchor_decay(con: duckdb.DuckDBPyConnection) -> tuple[float, float]:
    """Variância de log(valor_j / valor_i) para pares do mesmo atleta, em função dos dias
    entre eles: var ≈ a + b·dias (mínimos quadrados sobre faixas de 90 dias)."""
    pares = con.execute(f"""
        WITH s AS (SELECT player_id, snapshot_date d, ln(market_value_eur) lv
                   FROM silver.player_snapshot
                   WHERE source = 'transfermarkt' AND market_value_eur > 0)
        SELECT date_diff('day', a.d, b.d) dias, (b.lv - a.lv) dlv
        FROM s a JOIN s b ON a.player_id = b.player_id AND b.d > a.d
         AND date_diff('day', a.d, b.d) <= {MAX_PAIR_GAP}
    """).df()
    pares["faixa"] = (pares.dias // 90) * 90 + 45
    g = pares.groupby("faixa").dlv.agg(lambda x: float((x ** 2).mean()))
    b, a = np.polyfit(g.index.values.astype(float), g.values, 1)
    return max(float(a), 1e-4), max(float(b), 1e-6)


def blend(log_model, log_anchor, dias, sigma2_model: float, a: float, b: float):
    """Combina modelo e âncora pela incerteza; devolve (log_valor, peso_ancora)."""
    log_model = np.asarray(log_model, float)
    log_anchor = np.asarray(log_anchor, float)
    var_anchor = a + b * np.asarray(dias, float)
    w = np.where(np.isnan(log_anchor), 0.0, sigma2_model / (sigma2_model + var_anchor))
    out = np.where(np.isnan(log_anchor), log_model, w * log_anchor + (1 - w) * log_model)
    return out, w


def evaluate(df: pd.DataFrame, split: str) -> dict:
    """Treina antes de `split`, mede depois (mesmo critério para modelo e âncora)."""
    tr, te = df.d < pd.Timestamp(split), df.d >= pd.Timestamp(split)
    m = _model().fit(_matrix(df[tr]), np.log(df.v[tr]))
    res = m.predict(_matrix(df[te])) - np.log(df.v[te])
    return {"n_treino": int(tr.sum()), "n_teste": int(te.sum()),
            "mae_log": float(np.abs(res).mean()), "sigma2": float(np.mean(res ** 2)),
            "r2": float(1 - np.sum(res ** 2) / np.sum((np.log(df.v[te]) - np.log(df.v[te]).mean()) ** 2))}


def run(con: duckdb.DuckDBPyConnection, as_of: date | None = None, split: str | None = None,
        verbose: bool = True) -> pd.DataFrame:
    df = training_set(con)
    if len(df) < 200:
        raise ValueError(f"poucos valores com participação por jogo para treinar ({len(df)})")
    split = split or str(df.d.quantile(0.4).date())
    ev = evaluate(df, split)
    a, b = anchor_decay(con)
    model = _model().fit(_matrix(df), np.log(df.v))

    if as_of is None:
        as_of = con.execute("SELECT max(match_date) + 1 FROM silver.player_appearance").fetchone()[0]
    # atletas: último clube conhecido é do campeonato e jogaram (ou foram relacionados) no último ano
    atual = con.execute(f"""
        WITH ult AS (
            SELECT player_id, arg_max(team_id, snapshot_date) team_id,
                   arg_max(market_value_eur, snapshot_date) FILTER (WHERE market_value_eur > 0) ancora,
                   max(snapshot_date) FILTER (WHERE market_value_eur > 0) ancora_data
            FROM silver.player_snapshot WHERE source = 'transfermarkt' AND snapshot_date <= DATE '{as_of}'
            GROUP BY player_id
        )
        SELECT u.player_id, DATE '{as_of}' d, u.team_id, u.ancora, u.ancora_data
        FROM ult u
        WHERE u.team_id IN (SELECT DISTINCT team_id FROM silver.player_appearance
                            WHERE competition_key = '{COMPETITION}'
                              AND match_date >= DATE '{as_of}' - INTERVAL {WINDOW_DAYS} DAY)
    """).df()
    f = features(con, atual).merge(atual[["player_id", "ancora", "ancora_data"]], on="player_id")
    f = f[f.posicao.notna() & f.idade.notna()].copy()
    log_m = model.predict(_matrix(f))
    dias = (pd.Timestamp(as_of) - pd.to_datetime(f.ancora_data)).dt.days
    log_v, w = blend(log_m, np.log(f.ancora.astype(float)), dias, ev["sigma2"], a, b)

    out = pd.DataFrame({
        "player_id": f.player_id, "team_id": f.team_id, "posicao": f.posicao,
        "idade": f.idade.round(1),
        "valor_futpred_eur": np.round(np.exp(log_v), -4).astype("int64"),
        "valor_modelo_eur": np.round(np.exp(log_m), -4).astype("int64"),
        "ancora_eur": f.ancora, "ancora_data": pd.to_datetime(f.ancora_data).dt.date,
        "peso_ancora": np.round(w, 3),
        "minutos_12m": f.minutos, "titular_12m": f.titular, "gols_12m": f.gols, "assist_12m": f.assist,
        "calculado_em": as_of,
    })
    con.register("tmp_value", out)
    con.execute("""CREATE OR REPLACE TABLE gold.player_value AS
                   SELECT v.*, p.name AS nome FROM tmp_value v JOIN silver.player p USING (player_id)""")
    con.unregister("tmp_value")
    metrics = pd.DataFrame([{**ev, "corte_teste": split, "ancora_a": a, "ancora_b_por_dia": b,
                             "n_total": len(df), "calculado_em": as_of}])
    con.register("tmp_m", metrics)
    con.execute("CREATE OR REPLACE TABLE gold.player_value_model AS SELECT * FROM tmp_m")
    con.unregister("tmp_m")
    if verbose:
        print(f"  treino: {len(df)} valores com participação | teste a partir de {split}: "
              f"erro típico x{np.exp(ev['mae_log']):.2f}, R² {ev['r2']:.2f}")
        print(f"  âncora: var = {a:.3f} + {b:.5f}·dias (meia-vida do peso ≈ "
              f"{(ev['sigma2'] - a) / b if ev['sigma2'] > a else 0:.0f} dias)")
        print(f"  {len(out)} atletas avaliados em {as_of}")
    return out


def main(argv: list[str] | None = None) -> None:
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    from futpred import db
    ap = argparse.ArgumentParser(description="valor futpred")
    ap.add_argument("--db")
    ap.add_argument("--as-of", help="data da avaliação (padrão: dia seguinte ao último jogo com participação)")
    args = ap.parse_args(argv)
    con = db.connect(args.db)
    run(con, as_of=args.as_of)
    con.close()


if __name__ == "__main__":
    main()
