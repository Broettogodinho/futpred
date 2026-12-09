"""Transforma o JSON cru do Sofascore em linhas das tabelas silver.

Funções puras (sem rede, sem banco) -> fáceis de testar e reprocessar.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

SRC = "sofa"


def tid(team_id) -> str:
    return f"{SRC}:{team_id}"


def pid(player_id) -> str:
    return f"{SRC}:{player_id}"


def mid(event_id) -> str:
    return f"{SRC}:{event_id}"


def _ts(ts):
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)


def _date(ts):
    d = _ts(ts)
    return d.date() if d else None


# --------------------------------------------------------------------- jogo
def parse_event(ev: dict, competition_key: str, season_label: str,
                competition_format: str = "league") -> dict:
    rnd = ev.get("roundInfo") or {}
    knockout = bool(rnd.get("cupRoundType")) or competition_format == "cup"
    hs, as_ = ev.get("homeScore") or {}, ev.get("awayScore") or {}
    return {
        "match_id": mid(ev["id"]),
        "source": "sofascore",
        "competition_key": competition_key,
        "season_label": season_label,
        "kickoff_utc": _ts(ev.get("startTimestamp")),
        "round_label": rnd.get("name") or (str(rnd["round"]) if "round" in rnd else None),
        "is_knockout": knockout,
        "home_team_id": tid(ev["homeTeam"]["id"]),
        "away_team_id": tid(ev["awayTeam"]["id"]),
        # 'normaltime' exclui pênaltis da disputa; cai para 'current' se ausente
        "home_goals": hs.get("normaltime", hs.get("current")),
        "away_goals": as_.get("normaltime", as_.get("current")),
        "home_goals_ht": hs.get("period1"),
        "away_goals_ht": as_.get("period1"),
        "status": (ev.get("status") or {}).get("type"),
        "winner_code": ev.get("winnerCode"),
    }


def parse_formations(lineups_json: dict | None) -> dict:
    lj = lineups_json or {}
    return {"home_formation": (lj.get("home") or {}).get("formation"),
            "away_formation": (lj.get("away") or {}).get("formation")}


# ------------------------------------------------------------------ técnicos
def parse_managers(managers_json: dict | None) -> tuple[dict, list[dict]]:
    """/event/{id}/managers -> ({home_manager_id, away_manager_id}, linhas manager)."""
    mj = managers_json or {}
    ids, rows = {}, []
    for side in ("home", "away"):
        m = mj.get(f"{side}Manager")
        ids[f"{side}_manager_id"] = f"{SRC}:{m['id']}" if m else None
        if m:
            rows.append({"manager_id": f"{SRC}:{m['id']}", "name": m.get("name"),
                         "sofascore_id": m["id"]})
    return ids, rows


def parse_manager_profile(manager_json: dict) -> dict:
    m = manager_json["manager"]
    return {"manager_id": f"{SRC}:{m['id']}", "name": m.get("name"),
            "birth_date": _date(m.get("dateOfBirthTimestamp")),
            "nationality": (m.get("country") or {}).get("alpha3") or m.get("nationality"),
            "preferred_formation": m.get("preferredFormation"),
            "sofascore_id": m["id"]}


# ------------------------------------------------------------ transferências
# Códigos de transferHistory.type no Sofascore — CONFERIR com dados reais
# (rode `players` em 2-3 atletas emprestados e veja bronze.raw_payload)
TRANSFER_TYPE = {1: "loan", 2: "loan_return", 3: "transfer", 4: "free"}


def parse_transfers(player_sofa_id: int, transfers_json: dict | None) -> list[dict]:
    rows = []
    for t in (transfers_json or {}).get("transferHistory", []):
        fr, to = t.get("transferFrom") or {}, t.get("transferTo") or {}
        fee = t.get("transferFeeRaw") or {}
        rows.append({
            "player_id": pid(player_sofa_id),
            "source": "sofascore",
            "transfer_date": _date(t.get("transferDateTimestamp")),
            "from_team_id": tid(fr["id"]) if fr.get("id") else None,
            "from_team_name": fr.get("name") or t.get("fromTeamName"),
            "to_team_id": tid(to["id"]) if to.get("id") else None,
            "to_team_name": to.get("name") or t.get("toTeamName"),
            "transfer_type": TRANSFER_TYPE.get(t.get("type"), "other"),
            "fee_eur": fee.get("value") if fee.get("currency", "EUR") == "EUR" else None,
        })
    return [r for r in rows if r["transfer_date"] and r["to_team_id"]]


def parse_teams(ev: dict) -> list[dict]:
    rows = []
    for side in ("homeTeam", "awayTeam"):
        t = ev[side]
        rows.append({
            "team_id": tid(t["id"]),
            "name": t.get("name"),
            "country": (t.get("country") or {}).get("alpha3"),
            "sofascore_id": t["id"],
        })
    return rows


# ----------------------------------------------------- estatísticas de time
# coluna -> (chaves possíveis no JSON, nomes possíveis, usa 'Total' em vez de 'Value')
TEAM_STAT_MAP = {
    "possession_pct":      (["ballPossession"], ["ball possession"], False),
    "shots":               (["totalShotsOnGoal"], ["total shots"], False),
    "shots_on_target":     (["shotsOnGoal"], ["shots on target"], False),
    "big_chances":         (["bigChanceCreated"], ["big chances"], False),
    "big_chances_missed":  (["bigChanceMissed"], ["big chances missed"], False),
    "corners":             (["cornerKicks"], ["corner kicks"], False),
    "fouls":               (["fouls"], ["fouls"], False),
    "offsides":            (["offsides"], ["offsides"], False),
    "yellow_cards":        (["yellowCards"], ["yellow cards"], False),
    "red_cards":           (["redCards"], ["red cards"], False),
    "passes":              (["passes"], ["passes"], False),
    "passes_accurate":     (["accuratePasses"], ["accurate passes"], False),
    "long_balls":          (["accurateLongBalls"], ["long balls"], True),
    "long_balls_accurate": (["accurateLongBalls"], ["long balls"], False),
    "crosses":             (["accurateCross"], ["crosses"], True),
    "tackles":             (["totalTackle"], ["tackles", "total tackles"], False),
    "interceptions":       (["interceptionWon"], ["interceptions"], False),
    "expected_goals":      (["expectedGoals"], ["expected goals"], False),
}


PERIODS = ("ALL", "1ST", "2ND")


def _stat_items(stats_json: dict | None, period: str = "ALL") -> list[dict]:
    if not stats_json:
        return []
    for block in stats_json.get("statistics", []):
        if block.get("period") == period:
            return [it for g in block.get("groups", []) for it in g.get("statisticsItems", [])]
    return []


def _num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).split("/")[0].replace("%", "").strip()
    try:
        return float(s) if "." in s else int(s)
    except ValueError:
        return None


def parse_team_stats(ev: dict, stats_json: dict | None,
                     incidents_json: dict | None = None, period: str = "ALL") -> list[dict]:
    """Uma linha por time. period: 'ALL', '1ST' ou '2ND' (lista vazia se o período não existe)."""
    items = _stat_items(stats_json, period)
    if not items:
        return []
    by_key = {it.get("key"): it for it in items if it.get("key")}
    by_name = {str(it.get("name", "")).lower(): it for it in items}

    rows = []
    for is_home, side in ((True, "home"), (False, "away")):
        team = ev["homeTeam" if is_home else "awayTeam"]
        row = {"match_id": mid(ev["id"]), "team_id": tid(team["id"]), "is_home": is_home,
               "period": period}
        for col, (keys, names, use_total) in TEAM_STAT_MAP.items():
            it = next((by_key[k] for k in keys if k in by_key), None) or \
                 next((by_name[n] for n in names if n in by_name), None)
            if it is None:
                row[col] = None
                continue
            field = f"{side}Total" if use_total else f"{side}Value"
            row[col] = _num(it.get(field, it.get(side)))
        rows.append(row)

    # pênaltis vêm dos incidentes (não existem nas estatísticas) — só no jogo todo
    if incidents_json and period == "ALL":
        pen = Counter()
        for inc in incidents_json.get("incidents", []):
            home = inc.get("isHome")
            if inc.get("incidentType") == "goal" and inc.get("incidentClass") == "penalty":
                pen[(home, "scored")] += 1
            elif inc.get("incidentType") == "inGamePenalty" and inc.get("incidentClass") == "missed":
                pen[(home, "missed")] += 1
        for row in rows:
            row["penalties_scored"] = pen[(row["is_home"], "scored")]
            row["penalties_missed"] = pen[(row["is_home"], "missed")]
    return rows


# --------------------------------------------------- estatísticas de atleta
PLAYER_STAT_MAP = {
    "minutes": "minutesPlayed",
    "passes_total": "totalPass",
    "passes_accurate": "accuratePass",
    "key_passes": "keyPass",
    "assists": "goalAssist",
    "shots_on_target": "onTargetScoringAttempt",
    "shots_off_target": "shotOffTarget",
    "shots_blocked": "blockedScoringAttempt",
    "dribbles_attempted": "totalContest",
    "dribbles_won": "wonContest",
    "tackles": "totalTackle",
    "ball_recoveries": "ballRecovery",
    "interceptions": "interceptionWon",
    "fouls_committed": "fouls",
    "fouls_suffered": "wasFouled",
    "errors_lead_to_shot": "errorLeadToAShot",
    "errors_lead_to_goal": "errorLeadToAGoal",
    "saves": "saves",
    "goals": "goals",
    "rating": "rating",
}
# Sofascore omite a chave quando o valor é 0 -> preenche com 0 nesses campos
ZERO_DEFAULT = set(PLAYER_STAT_MAP) - {"rating"}

# Códigos de ausência (missingPlayers.reason) — conferir com dados reais
ABSENCE_REASON = {0: "other", 1: "injury", 2: "injury", 3: "suspension"}


def _cards(incidents_json: dict | None) -> Counter:
    c = Counter()
    for inc in (incidents_json or {}).get("incidents", []):
        if inc.get("incidentType") != "card" or not inc.get("player"):
            continue
        p = inc["player"]["id"]
        cls = inc.get("incidentClass")
        if cls == "yellow":
            c[(p, "y")] += 1
        elif cls == "red":
            c[(p, "r")] += 1
        elif cls == "yellowRed":  # segundo amarelo
            c[(p, "y")] += 1
            c[(p, "r")] += 1
    return c


def parse_lineups(ev: dict, lineups_json: dict | None,
                  incidents_json: dict | None = None):
    """Retorna (player_rows, player_match_rows, absence_rows)."""
    if not lineups_json:
        return [], [], []
    cards = _cards(incidents_json)
    players, stats, absences = {}, [], []
    for side, team_key in (("home", "homeTeam"), ("away", "awayTeam")):
        block = lineups_json.get(side) or {}
        team_id = tid(ev[team_key]["id"])
        for entry in block.get("players", []):
            p = entry["player"]
            players[p["id"]] = _player_row(p)
            st = entry.get("statistics") or {}
            row = {
                "match_id": mid(ev["id"]),
                "player_id": pid(p["id"]),
                "team_id": team_id,
                "is_starter": not entry.get("substitute", False),
                "position_played": entry.get("position") or p.get("position"),
                "yellow_cards": cards[(p["id"], "y")],
                "red_cards": cards[(p["id"], "r")],
            }
            for col, key in PLAYER_STAT_MAP.items():
                v = st.get(key)
                row[col] = (0 if v is None and col in ZERO_DEFAULT else v)
            stats.append(row)
        for miss in block.get("missingPlayers", []):
            p = miss["player"]
            players.setdefault(p["id"], _player_row(p))
            absences.append({
                "match_id": mid(ev["id"]),
                "player_id": pid(p["id"]),
                "team_id": team_id,
                "reason": ABSENCE_REASON.get(miss.get("reason"), "other"),
            })
    return list(players.values()), stats, absences


def _player_row(p: dict) -> dict:
    return {
        "player_id": pid(p["id"]),
        "name": p.get("name"),
        "birth_date": _date(p.get("dateOfBirthTimestamp")),
        "height_cm": p.get("height"),
        "preferred_foot": p.get("preferredFoot"),
        "position_main": p.get("position"),
        "sofascore_id": p["id"],
    }


def parse_player_profile(player_json: dict, snapshot_date) -> tuple[dict, dict]:
    """/player/{id} -> (linha player, linha player_snapshot)."""
    p = player_json["player"]
    base = _player_row(p)
    detailed = p.get("positionsDetailed") or []
    if detailed:
        base["position_main"] = detailed[0]
        base["position_secondary"] = detailed[1] if len(detailed) > 1 else None
    mv = p.get("proposedMarketValueRaw") or {}
    snap = {
        "player_id": pid(p["id"]),
        "snapshot_date": snapshot_date,
        "source": "sofascore",
        "team_id": tid(p["team"]["id"]) if p.get("team") else None,
        "market_value_eur": mv.get("value") if mv.get("currency", "EUR") == "EUR"
                            else None,
        "contract_until": _date(p.get("contractUntilTimestamp")),
    }
    return base, snap
