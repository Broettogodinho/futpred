"""Features pré-jogo + modelo baseline (1X2) com backtest por temporada.

Regra de ouro: toda feature de um jogo usa SÓ informação anterior ao jogo
(.shift(1) nas janelas móveis; Elo lido antes de ser atualizado).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

OUTCOMES = ["H", "D", "A"]
ROLL_COLS = ["gols_pro", "gols_contra", "shots_on_target", "shots_on_target_conc",
             "big_chances", "big_chances_conc", "pontos"]


# ---------------------------------------------------------------------- Elo
def add_elo(matches: pd.DataFrame, k: float = 20.0, home_adv: float = 60.0,
            season_regress: float = 1 / 3) -> pd.DataFrame:
    """Adiciona elo_home/elo_away PRÉ-jogo. matches ordenado por kickoff."""
    rating: dict[str, float] = {}
    last_season: dict[str, str] = {}
    eh, ea = [], []
    for r in matches.itertuples():
        for t in (r.home_team_id, r.away_team_id):
            rating.setdefault(t, 1500.0)
            if last_season.get(t) not in (None, r.season_label):
                rating[t] = 1500 + (rating[t] - 1500) * (1 - season_regress)
            last_season[t] = r.season_label
        h, a = rating[r.home_team_id], rating[r.away_team_id]
        eh.append(h); ea.append(a)
        exp_h = 1 / (1 + 10 ** ((a - h - home_adv) / 400))
        res = 1.0 if r.home_goals > r.away_goals else 0.5 if r.home_goals == r.away_goals else 0.0
        gd = abs(r.home_goals - r.away_goals)
        mult = 1.0 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8
        delta = k * mult * (res - exp_h)
        rating[r.home_team_id] = h + delta
        rating[r.away_team_id] = a - delta
    out = matches.copy()
    out["elo_home"], out["elo_away"] = eh, ea
    out["elo_diff"] = out["elo_home"] - out["elo_away"]
    return out


# ------------------------------------------------------------- forma recente
def team_form(team_match: pd.DataFrame, windows=(5, 10)) -> pd.DataFrame:
    """Médias móveis por time, deslocadas 1 jogo (só passado)."""
    tm = team_match.sort_values("kickoff_utc").copy()
    tm["pontos"] = np.select([tm.gols_pro > tm.gols_contra, tm.gols_pro == tm.gols_contra],
                             [3, 1], 0)
    g = tm.groupby("team_id", group_keys=False)
    feats = tm[["match_id", "team_id"]].copy()
    cols = [c for c in ROLL_COLS if c in tm.columns and tm[c].notna().any()]
    for w in windows:
        for c in cols:
            feats[f"{c}_m{w}"] = g[c].transform(
                lambda s: s.shift(1).rolling(w, min_periods=max(2, w // 2)).mean())
    feats["descanso_dias"] = g["kickoff_utc"].transform(
        lambda s: s.diff().dt.total_seconds() / 86400).clip(upper=14)
    return feats


def season_sources(con, competition_key: str, source: str | None = None) -> pd.DataFrame:
    """Uma fonte por temporada: a pedida, ou a com mais jogos finalizados.

    Evita contar o mesmo jogo duas vezes quando duas fontes cobrem a mesma temporada.
    """
    return con.execute("""
        WITH c AS (
            SELECT season_label, source, count(*) n FROM silver.match
            WHERE competition_key = ? AND status = 'finished' AND home_goals IS NOT NULL
              AND (? IS NULL OR source = ?)
            GROUP BY ALL)
        SELECT season_label, arg_max(source, n * 10 + (source <> 'football-data')::INT) AS source
        FROM c GROUP BY 1""", [competition_key, source, source]).df()


def build_dataset(con, competition_key: str, source: str | None = None) -> pd.DataFrame:
    con.register("tmp_src", season_sources(con, competition_key, source))
    matches = con.execute("""
        SELECT m.match_id, m.season_label, m.kickoff_utc, m.home_team_id, m.away_team_id,
               m.home_goals, m.away_goals
        FROM silver.match m JOIN tmp_src s USING (season_label, source)
        WHERE m.competition_key = ? AND m.status = 'finished' AND m.home_goals IS NOT NULL
        ORDER BY m.kickoff_utc, m.match_id""", [competition_key]).df()
    tm = con.execute("""
        SELECT t.match_id, t.team_id, t.kickoff_utc, t.gols_pro, t.gols_contra,
               t.shots_on_target, t.shots_on_target_conc, t.big_chances, t.big_chances_conc
        FROM silver.team_match t JOIN silver.match m USING (match_id)
        JOIN tmp_src s ON s.season_label = m.season_label AND s.source = m.source
        WHERE t.competition_key = ?""", [competition_key]).df()
    con.unregister("tmp_src")
    if tm.empty:  # fonte sem estatísticas de time: forma só com gols e pontos
        h = matches.assign(team_id=matches.home_team_id, gols_pro=matches.home_goals,
                           gols_contra=matches.away_goals)
        a = matches.assign(team_id=matches.away_team_id, gols_pro=matches.away_goals,
                           gols_contra=matches.home_goals)
        tm = pd.concat([h, a])[["match_id", "team_id", "kickoff_utc", "gols_pro", "gols_contra"]]

    df = add_elo(matches)
    form = team_form(tm)
    fcols = [c for c in form.columns if c not in ("match_id", "team_id")]
    df = df.merge(form.rename(columns={c: f"h_{c}" for c in fcols}),
                  left_on=["match_id", "home_team_id"], right_on=["match_id", "team_id"],
                  how="left").drop(columns="team_id")
    df = df.merge(form.rename(columns={c: f"a_{c}" for c in fcols}),
                  left_on=["match_id", "away_team_id"], right_on=["match_id", "team_id"],
                  how="left").drop(columns="team_id")
    for c in fcols:  # diferenças casa - fora (reduz dimensionalidade)
        df[f"d_{c}"] = df[f"h_{c}"] - df[f"a_{c}"]
    df["result"] = np.select([df.home_goals > df.away_goals, df.home_goals == df.away_goals],
                             ["H", "D"], "A")
    return df


# ----------------------------------------------------------------- backtest
def _market_probs(con, match_ids) -> pd.DataFrame:
    odds = con.execute("""SELECT match_id, odds_home, odds_draw, odds_away
                          FROM silver.match_odds WHERE match_id IS NOT NULL""").df()
    odds = odds[odds.match_id.isin(match_ids)].dropna()
    inv = 1 / odds[["odds_home", "odds_draw", "odds_away"]]
    probs = inv.div(inv.sum(axis=1), axis=0)  # remove a margem da casa
    probs.columns = ["p_H", "p_D", "p_A"]
    return pd.concat([odds[["match_id"]], probs], axis=1)


def _score(y, P) -> dict:
    P = np.clip(np.asarray(P, float), 1e-6, 1)
    P = P / P.sum(axis=1, keepdims=True)
    Y = pd.get_dummies(pd.Categorical(y, categories=OUTCOMES)).to_numpy(float)
    # calculado à mão: sklearn.log_loss reordena rótulos em ordem alfabética (A, D, H)
    return {"log_loss": float(-(Y * np.log(P)).sum(axis=1).mean()),
            "brier": float(((P - Y) ** 2).sum(axis=1).mean()),
            "acerto": accuracy_score(y, np.array(OUTCOMES)[P.argmax(axis=1)]),
            "n": len(y)}


def run_backtest(con, competition_key: str, test_seasons: int = 2, verbose=True,
                 source: str | None = None):
    df = build_dataset(con, competition_key, source)
    feat_cols = ["elo_diff"] + [c for c in df.columns if c.startswith("d_")]
    seasons = sorted(df.season_label.unique(), key=lambda s: str(s))
    if len(seasons) <= test_seasons:
        raise ValueError(f"Poucas temporadas ({len(seasons)}) para testar {test_seasons}.")

    rows, preds = [], []
    for test in seasons[-test_seasons:]:
        train = df[df.season_label < test].dropna(subset=feat_cols)
        tst = df[df.season_label == test]
        tst_ok = tst.dropna(subset=feat_cols)
        prior = train.result.value_counts(normalize=True).reindex(OUTCOMES).fillna(0).to_numpy()

        elo_m = LogisticRegression(max_iter=1000).fit(train[["elo_diff"]], train.result)
        full_m = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, C=0.5))
        full_m.fit(train[feat_cols], train.result)

        def order(m, X):  # colunas na ordem H, D, A
            p = m.predict_proba(X)
            classes = list(m.classes_)
            return p[:, [classes.index(o) for o in OUTCOMES]]

        p_full = order(full_m, tst_ok[feat_cols])
        res = {
            "temporada": test,
            "frequencia": _score(tst_ok.result, np.tile(prior, (len(tst_ok), 1))),
            "elo": _score(tst_ok.result, order(elo_m, tst_ok[["elo_diff"]])),
            "elo+forma": _score(tst_ok.result, p_full),
        }
        mk = _market_probs(con, tst_ok.match_id)
        if len(mk):
            j = tst_ok[["match_id", "result"]].reset_index(drop=True)
            j["i"] = range(len(j))
            j = j.merge(mk, on="match_id")
            res["mercado"] = _score(j.result, j[["p_H", "p_D", "p_A"]])
            res["elo+forma (mesmos jogos)"] = _score(j.result, p_full[j.i.to_numpy()])
        rows.append(res)
        preds.append(pd.DataFrame({"match_id": tst_ok.match_id.values, "p_home": p_full[:, 0],
                                   "p_draw": p_full[:, 1], "p_away": p_full[:, 2]}))

    out = pd.concat(preds)
    con.register("tmp_pred", out)
    con.execute("CREATE OR REPLACE TABLE gold.backtest_predictions AS SELECT * FROM tmp_pred")
    con.unregister("tmp_pred")

    if verbose:
        for r in rows:
            print(f"\n=== {competition_key} {r['temporada']} ===")
            for name, m in r.items():
                if name != "temporada":
                    print(f"  {name:<26} log_loss={m['log_loss']:.4f}  "
                          f"brier={m['brier']:.4f}  acerto={m['acerto']:.1%}  n={m['n']}")
        print("\nMenor log_loss = melhor. Referência: chutar 1/3 para tudo = "
              f"{math.log(3):.4f}.")
    return rows
