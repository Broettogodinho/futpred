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
       s.key_passes, s.passes_accurate, s.dribbles_won, s.dribbles_attempted, s.tackles, s.interceptions,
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
    att = out["dribbles_attempted"] if "dribbles_attempted" in out else out.dribbles_won
    out["dribbles_lost"] = (att - out.dribbles_won).clip(lower=0)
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
             FROM silver.team_match t JOIN silver.match m USING (match_id)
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


def coach_style_bonus(style: str | None, team_style: dict | None) -> float:
    """Bônus do técnico se o time real jogou no estilo escolhido (team_style: construcao/defesa)."""
    if not style or not team_style or style not in R.STYLE_MATCH:
        return 0.0
    col, labels = R.STYLE_MATCH[style]
    return R.COACH_STYLE_BONUS if team_style.get(col) in labels else 0.0


def validate_lineup(players: pd.DataFrame, formation: str, prices: pd.Series | None = None) -> list[str]:
    """Titulares. players: player_id, pos (grupo de origem), slot (vaga), team_id e,
    opcional, is_star. Retorna lista de problemas (vazia = ok)."""
    errs = []
    if "is_star" not in players:
        players = players.assign(is_star=False)
    bad = ~players.slot.isin(R.SLOTS)
    if bad.any():
        errs.append(f"Vaga inválida: {', '.join(players.slot[bad].astype(str))}")
        return errs
    d, m, f = R.FORMATIONS[formation]
    need = {"G": 1, "D": d, "M": m, "F": f}
    got = players.slot.map(R.SLOTS).value_counts().to_dict()
    for grp, n in need.items():
        if got.get(grp, 0) != n:
            errs.append(f"{R.POSITIONS[grp]}: precisa de {n}, tem {got.get(grp, 0)}")
    gol = players[players.slot == "GOL"]
    if (gol.pos != "G").any():
        errs.append("A vaga GOL é só para goleiros")
    if ((players.slot != "GOL") & (players.pos == "G")).any():
        errs.append("Goleiro só pode jogar na vaga GOL")
    if players.player_id.duplicated().any():
        errs.append("Atleta repetido")
    if players.is_star.sum() > R.MAX_STARS_PER_TEAM:
        errs.append(f"Máximo de {R.MAX_STARS_PER_TEAM} craque da estrela por time")
    normal = players[~players.is_star]
    club = normal.team_id.value_counts()
    if (club > R.MAX_PER_CLUB).any():
        errs.append(f"Máximo de {R.MAX_PER_CLUB} atletas do mesmo clube")
    if prices is not None:
        cost = prices.reindex(normal.player_id).sum()
        if cost > R.BUDGET + 1e-9:
            errs.append(f"Orçamento estourado: {cost:.2f} > {R.BUDGET:.0f} {R.CURRENCY}")
    return errs


def validate_bench(starters: pd.DataFrame, bench: pd.DataFrame, prices: pd.Series) -> list[str]:
    """Reservas: no máximo 1 por vaga, só para vagas com titular, e mais baratos que o
    titular mais barato da mesma vaga (craque da estrela não conta como referência)."""
    errs = []
    if "is_star" not in starters:
        starters = starters.assign(is_star=False)
    if bench.slot.duplicated().any():
        errs.append("Só 1 reserva por vaga")
    ref = starters[~starters.is_star].assign(price=lambda d: prices.reindex(d.player_id).values)
    cheapest = ref.groupby("slot").price.min()
    for r in bench.itertuples():
        if r.slot not in cheapest.index:
            errs.append(f"Sem titular {r.slot}: não há reserva {r.slot}")
        elif prices.get(r.player_id, 0) >= cheapest[r.slot]:
            errs.append(f"Reserva {r.slot} precisa custar menos que {cheapest[r.slot]:.2f}")
        if r.slot == "GOL" and r.pos != "G":
            errs.append("Reserva GOL precisa ser goleiro")
    if bench.player_id.isin(starters.player_id).any():
        errs.append("Reserva repetido entre os titulares")
    return errs


def _slot_points(rows: pd.DataFrame, slot_of: dict, style: str | None) -> pd.Series:
    """Pontos de cada atleta pelos critérios da vaga: recalcula os scouts com o grupo da vaga,
    aplica o estilo e o multiplicador da vaga."""
    r = rows.copy()
    r["slot"] = r.player_id.map(slot_of)
    r["pos"] = r.slot.map(R.SLOTS)
    pts = apply_style(scout_points(r), style)
    return (pts * r.slot.map(R.SLOT_MULT).values).set_axis(r.player_id)


def lineup_score(scored_round: pd.DataFrame, lineup: dict, captain: str,
                 style: str | None = None, coach_points_value: float = 0.0,
                 bench: dict | None = None, manual_subs: list[tuple[str, str]] | None = None) -> dict:
    """Pontuação de um time numa rodada.

    lineup: {player_id: vaga} dos titulares; bench: {vaga: player_id} dos reservas;
    manual_subs: [(sai, entra)] feitas na rodada. Titular que não jogou é trocado
    automaticamente pelo reserva da mesma vaga, se ele jogou. Total de trocas <= MAX_SUBS.
    Atleta sem jogo pontua 0.
    """
    bench = dict(bench or {})
    played = set(scored_round.player_id)
    slot_of = dict(lineup)
    subs = []
    for out_id, in_id in (manual_subs or []):
        if len(subs) >= R.MAX_SUBS or out_id not in slot_of:
            continue
        slot = slot_of.pop(out_id)
        slot_of[in_id] = slot
        bench = {k: v for k, v in bench.items() if v != in_id}
        subs.append((out_id, in_id, "manual"))
    for pid, slot in list(slot_of.items()):
        if len(subs) >= R.MAX_SUBS:
            break
        res = bench.get(slot)
        if pid not in played and res in played:
            slot_of.pop(pid)
            slot_of[res] = slot
            bench.pop(slot)
            subs.append((pid, res, "automática"))
    rows = scored_round[scored_round.player_id.isin(slot_of)]
    per = _slot_points(rows, slot_of, style) if len(rows) else pd.Series(dtype=float)
    per = per.groupby(level=0).sum().reindex(list(slot_of), fill_value=0.0)
    if captain in per.index:
        per[captain] *= R.CAPTAIN_MULT
    total = round(float(per.sum()) + coach_points_value, 2)
    return {"total": total, "por_atleta": per.round(2).to_dict(), "tecnico": coach_points_value,
            "substituicoes": subs}
