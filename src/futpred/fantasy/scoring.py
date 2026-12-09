"""Pontuação: scouts por atleta/jogo, pontos do técnico e pontuação de um time escalado."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import rules as R

BASE_SQL = """
SELECT s.match_id, s.player_id, p.name, s.team_id,
       coalesce(p.position_main, s.position_played) AS pos,
       m.competition_key, m.season_label, m.round_label, m.kickoff_utc,
       s.minutes, s.goals, s.assists, s.shots_on_target,
       coalesce(s.shots_off_target, 0) + coalesce(s.shots_blocked, 0) AS shots_off,
       s.key_passes, s.passes_accurate, s.dribbles_won, s.tackles, s.interceptions,
       s.ball_recoveries, s.fouls_suffered, s.fouls_committed, s.yellow_cards, s.red_cards,
       s.errors_lead_to_shot, s.errors_lead_to_goal, coalesce(s.saves, 0) AS saves,
       CASE WHEN s.team_id = m.home_team_id THEN m.away_goals ELSE m.home_goals END AS team_conceded,
       CASE WHEN s.team_id = m.home_team_id THEN m.away_team_id ELSE m.home_team_id END AS opponent_id,
       tms.possession_pct AS team_possession
FROM silver.player_match_stats s
JOIN silver.match m USING (match_id)
LEFT JOIN silver.player p USING (player_id)
LEFT JOIN silver.team_match_stats tms
       ON tms.match_id = s.match_id AND tms.team_id = s.team_id AND tms.period = 'ALL'
WHERE m.status = 'finished' AND s.minutes > 0
"""


def load_player_matches(con, competition_key=None, season=None) -> pd.DataFrame:
    sql, params = BASE_SQL, []
    if competition_key:
        sql += " AND m.competition_key = ?"; params.append(competition_key)
    if season:
        sql += " AND m.season_label = ?"; params.append(season)
    return con.execute(sql + " ORDER BY m.kickoff_utc", params).df()


def scout_points(df: pd.DataFrame) -> pd.DataFrame:
    """Adiciona uma coluna de pontos por scout ('pts:<scout>') e 'pontos' (total)."""
    out = df.copy()
    num = out.select_dtypes("number").columns
    out[num] = out[num].fillna(0)
    played60 = out.minutes >= R.MIN_MINUTES_CS
    gk = out.pos.eq("G")
    out["saves_gk"] = np.where(gk, out.saves, 0)
    out["conceded_gk"] = np.where(gk & played60, out.team_conceded, 0)
    out["played_60"] = played60.astype(int)
    cs = (out.team_conceded == 0) & played60
    for scout, (col, pts) in R.SCOUTS.items():
        if scout == "Sem sofrer gol":
            out[f"pts:{scout}"] = np.where(cs, out.pos.map(R.CLEAN_SHEET).fillna(0), 0.0)
        else:
            out[f"pts:{scout}"] = out[col] * pts
    pts_cols = [c for c in out.columns if c.startswith("pts:")]
    out["pontos"] = out[pts_cols].sum(axis=1).round(2)
    return out


def coach_points(con, competition_key=None, season=None) -> pd.DataFrame:
    sql = """SELECT m.match_id, m.round_label, m.season_label, m.competition_key,
                    t.team_id, t.manager_id, t.gols_pro, t.gols_contra
             FROM gold.team_match t JOIN silver.match m USING (match_id)
             WHERE m.status = 'finished'"""
    params = []
    if competition_key:
        sql += " AND m.competition_key = ?"; params.append(competition_key)
    if season:
        sql += " AND m.season_label = ?"; params.append(season)
    df = con.execute(sql, params).df()
    gd = (df.gols_pro - df.gols_contra).clip(-R.COACH["goal_diff_cap"], R.COACH["goal_diff_cap"])
    res = np.select([df.gols_pro > df.gols_contra, df.gols_pro == df.gols_contra],
                    [R.COACH["win"], R.COACH["draw"]], R.COACH["loss"])
    df["pontos"] = (res + R.COACH["per_goal_diff"] * gd).round(2)
    return df


def apply_style(scored: pd.DataFrame, style: str | None) -> pd.Series:
    """Pontos de cada linha com o bônus do estilo tático escolhido."""
    total = scored["pontos"].copy()
    if not style:
        return total
    cfg = R.STYLES[style]
    mask = pd.Series(True, index=scored.index)
    if cfg.get("condition"):
        mask = scored.eval(cfg["condition"]).fillna(False)
    bonus = sum(scored[f"pts:{s}"] for s in cfg["scouts"]) * (cfg["mult"] - 1)
    return (total + bonus.where(mask, 0)).round(2)


def validate_lineup(players: pd.DataFrame, formation: str, prices: pd.Series | None = None) -> list[str]:
    """players: colunas player_id, pos, team_id. Retorna lista de problemas (vazia = ok)."""
    errs = []
    d, m, f = R.FORMATIONS[formation]
    need = {"G": 1, "D": d, "M": m, "F": f}
    got = players.pos.value_counts().to_dict()
    for pos, n in need.items():
        if got.get(pos, 0) != n:
            errs.append(f"{R.POSITIONS[pos]}: precisa de {n}, tem {got.get(pos, 0)}")
    if players.player_id.duplicated().any():
        errs.append("Atleta repetido")
    club = players.team_id.value_counts()
    if (club > R.MAX_PER_CLUB).any():
        errs.append(f"Máximo de {R.MAX_PER_CLUB} atletas do mesmo clube")
    if prices is not None:
        cost = prices.reindex(players.player_id).sum()
        if cost > R.BUDGET + 1e-9:
            errs.append(f"Orçamento estourado: {cost:.2f} > {R.BUDGET:.0f}")
    return errs


def lineup_score(scored_round: pd.DataFrame, player_ids: list[str], captain: str,
                 style: str | None = None, coach_points_value: float = 0.0) -> dict:
    """Pontuação de um time escalado numa rodada (atleta que não jogou = 0)."""
    rows = scored_round[scored_round.player_id.isin(player_ids)].copy()
    rows["final"] = apply_style(rows, style)
    rows.loc[rows.player_id == captain, "final"] *= R.CAPTAIN_MULT
    per_player = rows.groupby("player_id")["final"].sum().reindex(player_ids, fill_value=0.0)
    total = round(float(per_player.sum()) + coach_points_value, 2)
    return {"total": total, "por_atleta": per_player.round(2).to_dict(), "tecnico": coach_points_value}
