"""Projeção de pontos por atleta para os próximos jogos — onde as análises do futpred entram.

proj = taxa base por 90 (shrinkage para a média da posição) × minutos esperados/90
       × fator do adversário (pontos da posição contra o perfil defensivo do adversário)
       + P(jogar 60+) × bônus + P(não sofrer gol) × bônus da posição − gols sofridos esperados (goleiro)

Tudo usa só jogos ANTERIORES ao corte (sem olhar o futuro).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import rules as R
from .scoring import load_player_matches, scout_points

K_MINUTES = 450        # peso da média da posição (em minutos) no shrinkage
PREV_SEASON_W = 0.5    # peso da temporada anterior
LAST_N = 5             # jogos do time para estimar minutos
HOME_CONCEDE = 0.9     # mandante sofre ~10% menos
FACTOR_CLIP = (0.8, 1.2)

RATE_COLS = [f"pts:{s}" for s in R.SCOUTS if s not in R.CONTEXT_SCOUTS]


def _prev_season(label: str) -> str:
    s = str(label)
    return str(int(s[:4]) - 1) if s[:4].isdigit() else s


def _team_goal_rates(con, competition_key, cutoff, n=10) -> pd.DataFrame:
    tm = con.execute("""SELECT team_id, kickoff_utc, gols_pro, gols_contra FROM silver.team_match
                        WHERE competition_key = ? AND kickoff_utc < ? ORDER BY kickoff_utc""",
                     [competition_key, cutoff]).df()
    league = (tm.gols_pro.mean() if len(tm) else 1.3)
    g = tm.groupby("team_id").tail(n).groupby("team_id")
    out = pd.DataFrame({"gf": g.gols_pro.mean(), "ga": g.gols_contra.mean(), "n": g.size()})
    # poucos jogos -> puxa para a média da liga
    w = out.n / (out.n + 5)
    out["gf"] = w * out.gf + (1 - w) * league
    out["ga"] = w * out.ga + (1 - w) * league
    return out, league


def _opponent_labels(con, competition_key, season) -> dict[str, str]:
    df = con.execute("""SELECT team_id, season_label, defesa FROM silver.team_season_style
                        WHERE competition_key = ? AND season_label IN (?, ?)""",
                     [competition_key, season, _prev_season(season)]).df()
    df["cur"] = df.season_label == season
    df = df.sort_values("cur").drop_duplicates("team_id", keep="last")  # atual > anterior
    return dict(zip(df.team_id, df.defesa))


def _opponent_factors(hist: pd.DataFrame, labels: dict[str, str]) -> pd.DataFrame:
    """Fator por (posição, defesa do adversário) aprendido do histórico."""
    h = hist.assign(opp_label=hist.opponent_id.map(labels).fillna("Equilibrado"))
    h["base"] = h[RATE_COLS].sum(axis=1)
    g = h.groupby(["pos", "opp_label"]).agg(pts=("base", "sum"), mins=("minutes", "sum"))
    g["rate"] = g.pts / g.mins
    pos_rate = h.groupby("pos").base.sum() / h.groupby("pos").minutes.sum()
    g["factor"] = (g.rate / g.index.get_level_values("pos").map(pos_rate)).clip(*FACTOR_CLIP)
    # pouca amostra -> fator 1
    g.loc[g.mins < 2000, "factor"] = 1.0
    return g["factor"]


def _poisson_outcomes(lam_for, lam_against, max_goals=8):
    gf = np.array([math.exp(-lam_for) * lam_for ** k / math.factorial(k) for k in range(max_goals + 1)])
    ga = np.array([math.exp(-lam_against) * lam_against ** k / math.factorial(k) for k in range(max_goals + 1)])
    m = np.outer(gf, ga)
    return m  # m[i, j] = P(marca i, sofre j)


def project_matches(con, competition_key: str, season: str, match_ids: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Projeta atletas e técnicos para os jogos informados (podem ser futuros).

    Retorna (projeção de atletas, projeção de técnicos/times).
    """
    fx = con.execute(f"""SELECT match_id, kickoff_utc, home_team_id, away_team_id FROM silver.match
                         WHERE match_id IN ({','.join('?' * len(match_ids))})""", match_ids).df()
    cutoff = fx.kickoff_utc.min()
    allp = load_player_matches(con, competition_key)
    hist = scout_points(allp[(allp.kickoff_utc < cutoff) &
                             allp.season_label.isin([season, _prev_season(season)])])
    if hist.empty:
        raise ValueError("Sem histórico antes desses jogos para projetar.")
    hist["w"] = np.where(hist.season_label == season, 1.0, PREV_SEASON_W)

    # taxa base por 90, com shrinkage para a média da posição
    hist["base"] = hist[RATE_COLS].sum(axis=1)
    agg = hist.assign(wpts=hist.base * hist.w, wmin=hist.minutes * hist.w).groupby(
        ["player_id"]).agg(name=("name", "last"), pos=("pos", "last"), team_id=("team_id", "last"),
                           wpts=("wpts", "sum"), wmin=("wmin", "sum"))
    pos_rate90 = hist.groupby("pos").base.sum() / hist.groupby("pos").minutes.sum() * 90
    prior = agg.pos.map(pos_rate90).fillna(pos_rate90.mean())
    agg["base90"] = (agg.wpts + prior * K_MINUTES / 90) / (agg.wmin + K_MINUTES) * 90

    # minutos esperados: últimos N jogos do time (ausente = 0)
    cur = hist[hist.season_label == season] if (hist.season_label == season).any() else hist
    team_games = (cur[["team_id", "match_id", "kickoff_utc"]].drop_duplicates()
                  .sort_values("kickoff_utc").groupby("team_id").tail(LAST_N))
    mins = cur.merge(team_games[["team_id", "match_id"]], on=["team_id", "match_id"])
    n_games = team_games.groupby("team_id").size()
    agg["exp_min"] = (mins.groupby("player_id").minutes.sum()
                      .reindex(agg.index, fill_value=0) / agg.team_id.map(n_games).fillna(1))
    agg["p60"] = ((mins[mins.minutes >= R.MIN_MINUTES_CS].groupby("player_id").size()
                   .reindex(agg.index, fill_value=0)) / agg.team_id.map(n_games).fillna(1))
    # só quem jogou pelo time na temporada atual (elenco)
    agg = agg[agg.index.isin(cur.player_id)]

    rates, league = _team_goal_rates(con, competition_key, cutoff)
    labels = _opponent_labels(con, competition_key, season)
    factors = _opponent_factors(hist, labels)

    rows, coach_rows = [], []
    for f in fx.itertuples():
        for team, opp, home in ((f.home_team_id, f.away_team_id, True), (f.away_team_id, f.home_team_id, False)):
            tr = rates.loc[team] if team in rates.index else pd.Series({"gf": league, "ga": league})
            orr = rates.loc[opp] if opp in rates.index else pd.Series({"gf": league, "ga": league})
            lam_against = (0.5 * tr.ga + 0.5 * orr.gf) * (HOME_CONCEDE if home else 1 / HOME_CONCEDE)
            lam_for = (0.5 * tr.gf + 0.5 * orr.ga) * (1 / HOME_CONCEDE if home else HOME_CONCEDE)
            p_cs = math.exp(-lam_against)
            m = _poisson_outcomes(lam_for, lam_against)
            i, j = np.indices(m.shape)
            gd = np.clip(i - j, -R.COACH["goal_diff_cap"], R.COACH["goal_diff_cap"])
            res = np.select([i > j, i == j], [R.COACH["win"], R.COACH["draw"]], R.COACH["loss"])
            coach_rows.append({"match_id": f.match_id, "team_id": team, "opponent_id": opp,
                               "mando": "casa" if home else "fora",
                               "p_vitoria": round(float(m[i > j].sum()), 3),
                               "p_empate": round(float(m[i == j].sum()), 3),
                               "proj_tecnico": round(float((m * (res + R.COACH["per_goal_diff"] * gd)).sum()), 2)})
            opp_label = labels.get(opp, "Equilibrado")
            squad = agg[agg.team_id == team]
            for pid, p in squad.iterrows():
                factor = float(factors.get((p.pos, opp_label), 1.0))
                base = p.base90 * p.exp_min / 90 * factor
                ctx = R.SCOUTS["Jogou 60+"][1] * p.p60
                ctx += p_cs * R.CLEAN_SHEET.get(p.pos, 0) * p.p60
                if p.pos == "G":
                    ctx += R.SCOUTS["Gol sofrido"][1] * lam_against * p.p60
                rows.append({
                    "match_id": f.match_id, "player_id": pid, "name": p["name"], "pos": p.pos,
                    "team_id": team, "opponent_id": opp, "mando": "casa" if home else "fora",
                    "min_esperados": round(p.exp_min), "base90": round(p.base90, 2),
                    "defesa_adversario": opp_label, "fator_adversario": round(factor, 3),
                    "p_sem_sofrer_gol": round(p_cs, 3), "projecao": round(base + ctx, 2)})
    proj = pd.DataFrame(rows)
    if not proj.empty:
        proj["explicacao"] = proj.apply(_explain, axis=1)
    return proj, pd.DataFrame(coach_rows)


def _explain(r) -> str:
    bits = [f"{r.min_esperados} min esperados", f"{r.base90:.1f} pts/90 de base",
            "joga em casa" if r.mando == "casa" else "joga fora"]
    if r.fator_adversario >= 1.03:
        bits.append(f"adversário '{r.defesa_adversario}' favorece {R.POSITIONS.get(r.pos, r.pos).lower()}s "
                    f"(+{(r.fator_adversario - 1) * 100:.0f}%)")
    elif r.fator_adversario <= 0.97:
        bits.append(f"adversário '{r.defesa_adversario}' dificulta (−{(1 - r.fator_adversario) * 100:.0f}%)")
    if r.pos in ("G", "D") and r.p_sem_sofrer_gol >= 0.35:
        bits.append(f"{r.p_sem_sofrer_gol:.0%} de chance de não sofrer gol")
    return "; ".join(bits)


def project_round(con, competition_key, season, round_label):
    ids = [r[0] for r in con.execute("""SELECT match_id FROM silver.match WHERE competition_key=?
                                         AND season_label=? AND round_label=?""",
                                      [competition_key, season, str(round_label)]).fetchall()]
    return project_matches(con, competition_key, season, ids)


def backtest(con, competition_key, season, rounds) -> pd.DataFrame:
    """Projeção × pontos reais por rodada, contra a referência 'média até aqui'."""
    allp = scout_points(load_player_matches(con, competition_key))
    out = []
    for rnd in rounds:
        proj, _ = project_round(con, competition_key, season, rnd)
        if proj.empty:
            continue
        real = allp[(allp.season_label == season) & (allp.round_label == str(rnd))]
        cutoff = real.kickoff_utc.min()
        before = allp[(allp.season_label == season) & (allp.kickoff_utc < cutoff)]
        naive = before.groupby("player_id").pontos.mean()
        j = proj.merge(real[["player_id", "pontos"]], on="player_id", how="left").fillna({"pontos": 0})
        j["naive"] = j.player_id.map(naive).fillna(before.pontos.mean())
        out.append({"rodada": rnd, "n": len(j),
                    "corr_projecao": round(j.projecao.corr(j.pontos, method="spearman"), 3),
                    "corr_media": round(j.naive.corr(j.pontos, method="spearman"), 3),
                    "mae_projecao": round((j.projecao - j.pontos).abs().mean(), 2),
                    "mae_media": round((j.naive - j.pontos).abs().mean(), 2)})
    return pd.DataFrame(out)
