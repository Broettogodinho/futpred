"""Modelo de placar (Poisson com ajuste Dixon-Coles e decaimento no tempo).

Cada time tem uma força de ATAQUE e uma de DEFESA. Gols esperados:
    mandante:  λ = exp(base + mando + ataque[casa] + defesa[fora])
    visitante: μ = exp(base +         ataque[fora] + defesa[casa])
(defesa > 0 = sofre mais gols). Jogos antigos pesam menos: peso = exp(-xi · dias).
O ajuste Dixon-Coles (rho) corrige a frequência de 0x0, 1x0, 0x1 e 1x1, que o
Poisson independente erra.

Da matriz de placares saem 1X2, mais/menos de 2,5 gols, ambos marcam e o placar
mais provável. Regra de ouro do projeto: cada previsão usa só jogos anteriores.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor

from .model import OUTCOMES, _market_probs, _score, add_elo, season_sources

MAX_GOALS = 10
XI = 0.0019            # meia-vida ~ 1 ano
WINDOW_DAYS = 4 * 365  # jogos mais antigos que isso nem entram
ALPHA = 0.002          # regularização L2: puxa times com poucos jogos para a média
RHO_GRID = np.round(np.arange(-0.20, 0.101, 0.01), 2)


@dataclass
class Fit:
    base: float
    home: float
    attack: dict[str, float]
    defense: dict[str, float]
    rho: float

    def rates(self, home_id: str, away_id: str) -> tuple[float, float]:
        a, d = self.attack, self.defense
        lam = math.exp(self.base + self.home + a.get(home_id, 0.0) + d.get(away_id, 0.0))
        mu = math.exp(self.base + a.get(away_id, 0.0) + d.get(home_id, 0.0))
        return lam, mu


# ------------------------------------------------------------------ matriz
def _tau(lam, mu, rho):
    """Fatores Dixon-Coles para (0,0), (0,1), (1,0), (1,1)."""
    return {(0, 0): 1 - lam * mu * rho, (0, 1): 1 + lam * rho,
            (1, 0): 1 + mu * rho, (1, 1): 1 - rho}


def score_matrix(lam: float, mu: float, rho: float, max_goals: int = MAX_GOALS) -> np.ndarray:
    g = np.arange(max_goals + 1)
    M = np.outer(poisson.pmf(g, lam), poisson.pmf(g, mu))
    for (i, j), t in _tau(lam, mu, rho).items():
        M[i, j] *= max(t, 0.0)
    return M / M.sum()


def summarize(M: np.ndarray) -> dict:
    n = M.shape[0]
    i, j = np.indices(M.shape)
    best = np.unravel_index(M.argmax(), M.shape)
    return {
        "p_home": float(M[i > j].sum()), "p_draw": float(np.trace(M)), "p_away": float(M[i < j].sum()),
        "p_over25": float(M[i + j >= 3].sum()),
        "p_btts": float(M[1:, 1:].sum()),
        "placar_provavel": f"{best[0]}x{best[1]}", "p_placar_provavel": float(M[best]),
        "gols_esp_casa": float((M.sum(axis=1) * np.arange(n)).sum()),
        "gols_esp_fora": float((M.sum(axis=0) * np.arange(n)).sum()),
    }


# ---------------------------------------------------------------- ajuste
def fit(matches: pd.DataFrame, as_of: pd.Timestamp, xi: float = XI,
        alpha: float = ALPHA) -> Fit | None:
    """Ajusta com os jogos ANTERIORES a as_of (kickoff_utc < as_of)."""
    m = matches[(matches.kickoff_utc < as_of)
                & (matches.kickoff_utc >= as_of - pd.Timedelta(days=WINDOW_DAYS))]
    if len(m) < 100:
        return None
    days = (as_of - m.kickoff_utc).dt.total_seconds().to_numpy() / 86400
    w = np.exp(-xi * days)
    teams = sorted(set(m.home_team_id) | set(m.away_team_id))
    idx = {t: k for k, t in enumerate(teams)}
    n, T = len(m), len(teams)
    hi = m.home_team_id.map(idx).to_numpy()
    ai = m.away_team_id.map(idx).to_numpy()
    rows = np.arange(2 * n)
    # colunas: [mando | ataque(T) | defesa(T)]
    att = np.concatenate([hi, ai]) + 1
    dfn = np.concatenate([ai, hi]) + 1 + T
    X = sparse.csr_matrix(
        (np.ones(5 * n), (np.concatenate([np.arange(n), rows, rows]),
                          np.concatenate([np.zeros(n, int), att, dfn]))),
        shape=(2 * n, 1 + 2 * T))
    y = np.concatenate([m.home_goals.to_numpy(), m.away_goals.to_numpy()]).astype(float)
    sw = np.concatenate([w, w])
    reg = PoissonRegressor(alpha=alpha / sw.sum() * len(sw), max_iter=300)
    reg.fit(X, y, sample_weight=sw)
    coef = reg.coef_
    attack = {t: float(coef[1 + k]) for t, k in idx.items()}
    defense = {t: float(coef[1 + T + k]) for t, k in idx.items()}
    f = Fit(float(reg.intercept_), float(coef[0]), attack, defense, 0.0)

    # rho: máxima verossimilhança ponderada só nos placares baixos (onde ele atua)
    lam = np.exp(f.base + f.home + coef[1 + hi] + coef[1 + T + ai])
    mu = np.exp(f.base + coef[1 + ai] + coef[1 + T + hi])
    hg, ag = m.home_goals.to_numpy(), m.away_goals.to_numpy()
    low = (hg <= 1) & (ag <= 1)
    c00, c01 = (hg == 0) & (ag == 0), (hg == 0) & (ag == 1)
    c10, c11 = (hg == 1) & (ag == 0), (hg == 1) & (ag == 1)
    best, best_ll = 0.0, -np.inf
    for rho in RHO_GRID:
        t = np.select([c00, c01, c10, c11],
                      [1 - lam * mu * rho, 1 + lam * rho, 1 + mu * rho, np.full(n, 1 - rho)], 1.0)
        if (t[low] <= 0).any():
            continue
        # verossimilhança Dixon-Coles = Poisson × τ; só τ depende de rho
        ll = float((w[low] * np.log(t[low])).sum())
        if ll > best_ll:
            best, best_ll = float(rho), ll
    f.rho = best
    return f


def predict_row(f: Fit, home_id: str, away_id: str) -> dict:
    lam, mu = f.rates(home_id, away_id)
    return {"lambda_casa": lam, "lambda_fora": mu, **summarize(score_matrix(lam, mu, f.rho))}


# ------------------------------------------------------------------ dados
def load_matches(con, competition_key: str, source: str | None = None) -> pd.DataFrame:
    con.register("tmp_src", season_sources(con, competition_key, source))
    df = con.execute("""
        SELECT m.match_id, m.season_label, m.kickoff_utc, m.home_team_id, m.away_team_id,
               m.home_goals, m.away_goals
        FROM silver.match m JOIN tmp_src s USING (season_label, source)
        WHERE m.competition_key = ? AND m.status = 'finished' AND m.home_goals IS NOT NULL
        ORDER BY m.kickoff_utc, m.match_id""", [competition_key]).df()
    con.unregister("tmp_src")
    df["kickoff_utc"] = pd.to_datetime(df.kickoff_utc)
    return df


# --------------------------------------------------------------- backtest
def _binary_ll(y: np.ndarray, p: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def run_backtest(con, competition_key: str, test_seasons: int = 3, refit_days: int = 7,
                 verbose: bool = True, source: str | None = None, xi: float = XI,
                 alpha: float = ALPHA, save: bool = True, seasons_to_test: list | None = None) -> list[dict]:
    """Rodada a rodada: reajusta a cada `refit_days` e prevê os jogos da janela seguinte."""
    df = load_matches(con, competition_key, source)
    seasons = sorted(df.season_label.unique(), key=str)
    if len(seasons) <= test_seasons:
        raise ValueError(f"Poucas temporadas ({len(seasons)}) para testar {test_seasons}.")
    elo = add_elo(df)[["match_id", "elo_diff"]]
    rows, preds = [], []
    for test in seasons_to_test or seasons[-test_seasons:]:
        tst = df[df.season_label == test]
        start = tst.kickoff_utc.min().normalize()
        out = []
        cut = start
        while cut <= tst.kickoff_utc.max():
            nxt = cut + pd.Timedelta(days=refit_days)
            block = tst[(tst.kickoff_utc >= cut) & (tst.kickoff_utc < nxt)]
            if len(block):
                f = fit(df, cut, xi=xi, alpha=alpha)
                if f is not None:
                    for r in block.itertuples():
                        out.append({"match_id": r.match_id, **predict_row(f, r.home_team_id, r.away_team_id)})
            cut = nxt
        p = pd.DataFrame(out).merge(tst, on="match_id")
        y = np.select([p.home_goals > p.away_goals, p.home_goals == p.away_goals], ["H", "D"], "A")
        P = p[["p_home", "p_draw", "p_away"]].to_numpy()
        res = {"temporada": test, "placar (Dixon-Coles)": _score(y, P)}

        # Elo, mesma divisão treino/teste do modelo 1X2 atual
        from sklearn.linear_model import LogisticRegression
        tr = df[df.season_label < test].merge(elo, on="match_id")
        tr_y = np.select([tr.home_goals > tr.away_goals, tr.home_goals == tr.away_goals], ["H", "D"], "A")
        lr = LogisticRegression(max_iter=1000).fit(tr[["elo_diff"]], tr_y)
        te = p.merge(elo, on="match_id")
        pe = lr.predict_proba(te[["elo_diff"]])
        pe = pe[:, [list(lr.classes_).index(o) for o in OUTCOMES]]
        res["elo"] = _score(y, pe)

        mk = _market_probs(con, p.match_id)
        if len(mk):
            j = p[["match_id"]].assign(i=range(len(p))).merge(mk, on="match_id")
            res["mercado"] = _score(y[j.i], j[["p_H", "p_D", "p_A"]])
            res["placar (mesmos jogos)"] = _score(y[j.i], P[j.i])
        total = (p.home_goals + p.away_goals).to_numpy()
        base_over = float((df[df.season_label < test].eval("home_goals + away_goals") >= 3).mean())
        base_btts = float(((df[df.season_label < test].home_goals > 0)
                           & (df[df.season_label < test].away_goals > 0)).mean())
        btts = ((p.home_goals > 0) & (p.away_goals > 0)).to_numpy().astype(float)
        res["mais de 2,5"] = {"modelo": _binary_ll((total >= 3).astype(float), p.p_over25.to_numpy()),
                              "frequencia": _binary_ll((total >= 3).astype(float), np.full(len(p), base_over))}
        res["ambos marcam"] = {"modelo": _binary_ll(btts, p.p_btts.to_numpy()),
                               "frequencia": _binary_ll(btts, np.full(len(p), base_btts))}
        rows.append(res)
        preds.append(p[["match_id", "p_home", "p_draw", "p_away", "p_over25", "p_btts",
                        "placar_provavel", "lambda_casa", "lambda_fora"]])

    allp = pd.concat(preds)
    if not save:
        return rows
    con.register("tmp_sp", allp)
    con.execute("CREATE OR REPLACE TABLE gold.scoreline_predictions AS SELECT * FROM tmp_sp")
    con.unregister("tmp_sp")

    if verbose:
        for r in rows:
            print(f"\n=== {competition_key} {r['temporada']} ===")
            for name, m in r.items():
                if name == "temporada":
                    continue
                if "log_loss" in m:
                    print(f"  {name:<24} log_loss={m['log_loss']:.4f}  brier={m['brier']:.4f}  "
                          f"acerto={m['acerto']:.1%}  n={m['n']}")
                else:
                    print(f"  {name:<24} log_loss modelo={m['modelo']:.4f}  "
                          f"frequência={m['frequencia']:.4f}")
    return rows


# ------------------------------------------------------------ forças atuais
def current_strengths(con, competition_key: str, source: str | None = None) -> pd.DataFrame:
    """Ajuste com todos os jogos até hoje -> gold.team_strength e gold.scoreline_params."""
    df = load_matches(con, competition_key, source)
    as_of = df.kickoff_utc.max() + pd.Timedelta(days=1)
    f = fit(df, as_of)
    last = df[df.season_label == df.season_label.max()]
    teams = sorted(set(last.home_team_id) | set(last.away_team_id))
    st = pd.DataFrame({
        "competition_key": competition_key, "team_id": teams,
        "ataque": [f.attack.get(t, 0.0) for t in teams],
        "defesa": [f.defense.get(t, 0.0) for t in teams],
    })
    # em gols por jogo contra um adversário médio, em campo neutro (mais legível que log)
    st["gols_marcados_esp"] = np.exp(f.base + f.home / 2 + st.ataque)
    st["gols_sofridos_esp"] = np.exp(f.base + f.home / 2 + st.defesa)
    params = pd.DataFrame([{"competition_key": competition_key, "base": f.base, "mando": f.home,
                            "rho": f.rho, "ajustado_ate": as_of.date()}])
    con.register("tmp_st", st)
    con.register("tmp_pa", params)
    con.execute("CREATE OR REPLACE TABLE gold.team_strength AS SELECT * FROM tmp_st")
    con.execute("CREATE OR REPLACE TABLE gold.scoreline_params AS SELECT * FROM tmp_pa")
    con.unregister("tmp_st")
    con.unregister("tmp_pa")
    return st
