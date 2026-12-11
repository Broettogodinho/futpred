"""API-Football (api-sports.io v3) — stats de time/atleta, escalações e técnicos.

- Plano grátis: 100 req/dia e 10 req/min (intervalo >= 6,5 s; para em ~95 req/dia).
- Chave em API_FOOTBALL_KEY (variável de ambiente ou .env na raiz). Nunca imprimir.
- Toda resposta vai crua para bronze.raw_payload (source='api-football').
- Regra nº 1: NÃO insere nem duplica jogos em silver.match — apenas casa com jogos
  existentes (mesma competição/temporada/times, data ±2 dias) e atualiza formação,
  técnicos e flags, gravando stats em silver.team_match_stats / player_match_stats.
"""
from __future__ import annotations

import csv
import json
import os
import time
import urllib.parse
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

from .footballdata import _alias_map, norm

BASE = "https://v3.football.api-sports.io"
SOURCE = "api-football"
ROOT = Path(__file__).resolve().parents[3]
UNMATCHED_LOG = ROOT / "logs" / "apif_sem_par.csv"
FINISHED_STATUSES = {"FT", "AET", "PEN"}
DEFAULT_SEASONS = ["2026", "2025", "2024", "2023", "2022", "2021"]


class QuotaReachedError(RuntimeError):
    """Cota diária de segurança atingida na API-Football."""


def api_key() -> str:
    key = os.environ.get("API_FOOTBALL_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("API_FOOTBALL_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit("Defina API_FOOTBALL_KEY no .env (chave da API-Football / api-sports.io).")
    return key


def canonical_endpoint(path: str, params: dict | None = None) -> str:
    ep = "/" + path.lstrip("/")
    if params:
        q = urllib.parse.urlencode(sorted((k, str(v)) for k, v in params.items()))
        ep = f"{ep}?{q}"
    return ep


def _extract_errors(payload: dict | None) -> dict:
    if not isinstance(payload, dict):
        return {}
    errs = payload.get("errors")
    if isinstance(errs, dict) and errs:
        return errs
    if isinstance(errs, list) and errs:
        return {"error": "; ".join(str(e) for e in errs)}
    return {}


class ApiFootballClient:
    def __init__(
        self,
        con: duckdb.DuckDBPyConnection,
        key: str | None = None,
        min_interval: float = 6.5,
        max_daily_requests: int = 95,
        session=None,
    ):
        self.con = con
        self.key = key
        self.min_interval = min_interval
        self.max_daily_requests = max_daily_requests
        self._session = session
        self._last = 0.0
        self.requests_used = 0
        self.daily_used: int | None = None
        self.daily_limit: int | None = None

    @property
    def session(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
            self._session.headers["x-apisports-key"] = self.key or api_key()
            self._session.headers["Accept"] = "application/json"
        return self._session

    def status(self) -> tuple[int | None, int | None]:
        """Consulta GET /status (sem cache) para verificar cota usada no dia."""
        resp = self.session.get(BASE + "/status", timeout=30)
        if resp.status_code != 200:
            return None, None
        data = resp.json() or {}
        r = data.get("response")
        if isinstance(r, dict):
            reqs = r.get("requests") or {}
            cur = reqs.get("current")
            lim = reqs.get("limit_day")
            if cur is not None:
                self.daily_used = int(cur)
            if lim is not None:
                self.daily_limit = int(lim)
        return self.daily_used, self.daily_limit

    def _update_quota_headers(self, headers: dict) -> None:
        h = {k.lower(): v for k, v in (headers or {}).items()}
        lim = h.get("x-ratelimit-requests-limit")
        rem = h.get("x-ratelimit-requests-remaining")
        if lim is not None and rem is not None:
            try:
                self.daily_limit = int(lim)
                self.daily_used = int(lim) - int(rem)
            except ValueError:
                pass
        elif self.daily_used is not None:
            self.daily_used += 1

    def get(self, path: str, params: dict | None = None, refresh: bool = False) -> dict | None:
        """GET com cache em bronze.raw_payload, controle de intervalo e cota diária."""
        endpoint = canonical_endpoint(path, params)
        if not refresh:
            row = self.con.execute(
                "SELECT status_code, payload FROM bronze.raw_payload WHERE source=? AND endpoint=?",
                [SOURCE, endpoint],
            ).fetchone()
            if row is not None and row[0] == 200 and row[1] is not None:
                return json.loads(row[1])

        if self.daily_used is not None and self.daily_used >= self.max_daily_requests:
            raise QuotaReachedError(
                f"Limite diário de segurança atingido ({self.daily_used}/{self.daily_limit or 100})."
            )

        resp = None
        payload = None
        for attempt in range(3):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            resp = self.session.get(BASE + endpoint, timeout=30)
            self._last = time.time()
            self.requests_used += 1
            self._update_quota_headers(resp.headers)

            if resp.status_code == 429:
                if self.min_interval > 0:
                    time.sleep(61)
                continue

            payload = resp.json() if resp.status_code == 200 else None
            errs = _extract_errors(payload)
            if "rateLimit" in errs:
                if self.min_interval > 0 and attempt < 2:
                    time.sleep(61)
                    continue
            if "requests" in errs:
                raise QuotaReachedError(f"Cota diária esgotada: {errs['requests']}")
            break

        assert resp is not None
        errs = _extract_errors(payload)
        stored_status = resp.status_code
        if resp.status_code == 200 and errs:
            # Guarda o JSON cru em bronze, mas sem status 200 para não travar após upgrade de plano
            stored_status = 403 if "plan" in errs else 429

        self.con.execute(
            "INSERT OR REPLACE INTO bronze.raw_payload VALUES (?, ?, ?, ?, ?)",
            [
                SOURCE,
                endpoint,
                datetime.now(timezone.utc).replace(tzinfo=None),
                stored_status,
                json.dumps(payload) if payload is not None else None,
            ],
        )

        if resp.status_code in (403, 404):
            return None
        if resp.status_code != 200:
            raise RuntimeError(f"api-football {resp.status_code} em {endpoint}: {resp.text[:200]}")
        return payload

    def fixtures_list(self, league_id: int, season: str | int, refresh: bool = False) -> dict | None:
        return self.get("/fixtures", {"league": league_id, "season": str(season)}, refresh=refresh)

    def fixtures_by_ids(self, fixture_ids: list[int], refresh: bool = False) -> dict | None:
        ids_str = "-".join(str(i) for i in sorted(set(int(x) for x in fixture_ids)))
        return self.get("/fixtures", {"ids": ids_str}, refresh=refresh)

    def fixture_by_id(self, fixture_id: int, refresh: bool = False) -> dict | None:
        return self.get("/fixtures", {"id": int(fixture_id)}, refresh=refresh)


# ------------------------------------------------------------------ parsing puro (sem I/O)
def _to_int(val) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val).strip().rstrip("%")
    try:
        return int(float(s))
    except ValueError:
        return None


def _to_float(val) -> float | None:
    if val is None or val == "":
        return None
    s = str(val).strip().rstrip("%")
    if s in ("-", "–"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_passes_accurate(raw_accuracy, passes_total: int | None) -> int | None:
    if raw_accuracy is None or raw_accuracy == "":
        return None
    s = str(raw_accuracy).strip()
    if s.endswith("%"):
        pct = _to_float(s)
        if pct is None or passes_total is None:
            return None
        return round(passes_total * pct / 100.0)
    return _to_int(s)


def _sum_optional(values: list[int | None]) -> int | None:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def parse_fixture(
    fixture: dict,
    match_id: str | None = None,
    team_id_map: dict[int, str] | None = None,
) -> dict:
    """Converte 1 objeto fixture completo da API-Football para dicionários no formato silver.

    Função pura (sem I/O), pronta para testes unitários.
    """
    fx = fixture.get("fixture") or {}
    teams = fixture.get("teams") or {}
    home_api_id = (teams.get("home") or {}).get("id")
    away_api_id = (teams.get("away") or {}).get("id")

    mid = match_id or f"apif:{fx.get('id')}"
    tmap = team_id_map or {}

    def resolve_tid(api_tid: int | None) -> str | None:
        if api_tid is None:
            return None
        return tmap.get(int(api_tid), f"apif:{api_tid}")

    # 1. Lineups -> formações e técnicos
    home_formation = None
    away_formation = None
    home_manager_id = None
    away_manager_id = None
    managers: dict[str, dict] = {}

    for lu in fixture.get("lineups") or []:
        tid = (lu.get("team") or {}).get("id")
        formation = lu.get("formation") or None
        coach = lu.get("coach") or {}
        cid = coach.get("id")
        cname = coach.get("name")
        mgr_id = None
        if cid is not None:
            mgr_id = f"apif:{cid}"
            managers[mgr_id] = {"manager_id": mgr_id, "name": cname}
        if tid == home_api_id:
            home_formation = formation
            home_manager_id = mgr_id
        elif tid == away_api_id:
            away_formation = formation
            away_manager_id = mgr_id

    # 2. Players -> silver.player, silver.player_match_stats e somas para silver.team_match_stats
    players_dim: dict[str, dict] = {}
    player_stats: list[dict] = []
    team_player_aggs: dict[int, dict[str, list[int | None]]] = {}
    teams_with_players: set[int] = set()

    for team_block in fixture.get("players") or []:
        api_tid = (team_block.get("team") or {}).get("id")
        if api_tid is None:
            continue
        internal_tid = resolve_tid(api_tid)
        plist = team_block.get("players") or []
        if plist:
            teams_with_players.add(int(api_tid))
        agg = team_player_aggs.setdefault(
            int(api_tid),
            {"tackles": [], "interceptions": [], "penalties_scored": [], "penalties_missed": []},
        )

        for entry in plist:
            p = entry.get("player") or {}
            pid = p.get("id")
            if pid is None:
                continue
            player_id = f"apif:{pid}"
            players_dim[player_id] = {"player_id": player_id, "name": p.get("name")}

            slist = entry.get("statistics") or []
            s0 = slist[0] if slist else {}
            games = s0.get("games") or {}
            shots = s0.get("shots") or {}
            goals = s0.get("goals") or {}
            passes = s0.get("passes") or {}
            tackles = s0.get("tackles") or {}
            dribbles = s0.get("dribbles") or {}
            fouls = s0.get("fouls") or {}
            cards = s0.get("cards") or {}
            penalty = s0.get("penalty") or {}

            raw_minutes = _to_int(games.get("minutes"))
            sub = games.get("substitute")
            is_starter = (not bool(sub)) if sub is not None else None
            pos = games.get("position")

            if raw_minutes is None:
                # Atleta que não entrou: minutes = 0, demais estatísticas NULL
                player_stats.append({
                    "match_id": mid,
                    "player_id": player_id,
                    "team_id": internal_tid,
                    "is_starter": is_starter,
                    "minutes": 0,
                    "position_played": pos,
                    "passes_total": None,
                    "passes_accurate": None,
                    "key_passes": None,
                    "assists": None,
                    "shots_on_target": None,
                    "shots_off_target": None,
                    "shots_blocked": None,
                    "dribbles_attempted": None,
                    "dribbles_won": None,
                    "tackles": None,
                    "ball_recoveries": None,
                    "interceptions": None,
                    "fouls_committed": None,
                    "fouls_suffered": None,
                    "errors_lead_to_shot": None,
                    "errors_lead_to_goal": None,
                    "saves": None,
                    "goals": None,
                    "yellow_cards": None,
                    "red_cards": None,
                    "rating": None,
                })
                continue

            passes_total = _to_int(passes.get("total"))
            passes_acc = _parse_passes_accurate(passes.get("accuracy"), passes_total)
            shots_total = _to_int(shots.get("total"))
            shots_on = _to_int(shots.get("on"))
            shots_off = (
                max(0, shots_total - (shots_on or 0)) if shots_total is not None else None
            )

            t_tot = _to_int(tackles.get("total"))
            t_int = _to_int(tackles.get("interceptions"))
            pen_sc = _to_int(penalty.get("scored"))
            pen_ms = _to_int(penalty.get("missed"))

            agg["tackles"].append(t_tot)
            agg["interceptions"].append(t_int)
            agg["penalties_scored"].append(pen_sc)
            agg["penalties_missed"].append(pen_ms)

            player_stats.append({
                "match_id": mid,
                "player_id": player_id,
                "team_id": internal_tid,
                "is_starter": is_starter,
                "minutes": raw_minutes,
                "position_played": pos,
                "passes_total": passes_total,
                "passes_accurate": passes_acc,
                "key_passes": _to_int(passes.get("key")),
                "assists": _to_int(goals.get("assists")),
                "shots_on_target": shots_on,
                "shots_off_target": shots_off,
                "shots_blocked": None,
                "dribbles_attempted": _to_int(dribbles.get("attempts")),
                "dribbles_won": _to_int(dribbles.get("success")),
                "tackles": t_tot,
                "ball_recoveries": None,
                "interceptions": t_int,
                "fouls_committed": _to_int(fouls.get("committed")),
                "fouls_suffered": _to_int(fouls.get("drawn")),
                "errors_lead_to_shot": None,
                "errors_lead_to_goal": None,
                "saves": _to_int(goals.get("saves")),
                "goals": _to_int(goals.get("total")),
                "yellow_cards": _to_int(cards.get("yellow")),
                "red_cards": _to_int(cards.get("red")),
                "rating": _to_float(games.get("rating")),
            })

    # 3. Statistics -> silver.team_match_stats (period='ALL' apenas)
    team_stats: list[dict] = []
    teams_with_stats: set[int] = set()

    for stat_block in fixture.get("statistics") or []:
        api_tid = (stat_block.get("team") or {}).get("id")
        if api_tid is None:
            continue
        raw_stats = stat_block.get("statistics") or []
        if not raw_stats:
            continue
        teams_with_stats.add(int(api_tid))
        smap = {item.get("type"): item.get("value") for item in raw_stats}
        agg = team_player_aggs.get(int(api_tid), {})

        team_stats.append({
            "match_id": mid,
            "team_id": resolve_tid(api_tid),
            "period": "ALL",
            "is_home": (api_tid == home_api_id),
            "possession_pct": _to_float(smap.get("Ball Possession")),
            "shots": _to_int(smap.get("Total Shots")),
            "shots_on_target": _to_int(smap.get("Shots on Goal")),
            "big_chances": None,
            "big_chances_missed": None,
            "corners": _to_int(smap.get("Corner Kicks")),
            "fouls": _to_int(smap.get("Fouls")),
            "offsides": _to_int(smap.get("Offsides")),
            "yellow_cards": _to_int(smap.get("Yellow Cards")),
            "red_cards": _to_int(smap.get("Red Cards")),
            "passes": _to_int(smap.get("Total passes")),
            "passes_accurate": _to_int(smap.get("Passes accurate")),
            "long_balls": None,
            "long_balls_accurate": None,
            "crosses": None,
            "tackles": _sum_optional(agg.get("tackles", [])),
            "interceptions": _sum_optional(agg.get("interceptions", [])),
            "expected_goals": _to_float(smap.get("expected_goals")),
            "penalties_scored": _sum_optional(agg.get("penalties_scored", [])),
            "penalties_missed": _sum_optional(agg.get("penalties_missed", [])),
            "shots_inside_box": _to_int(smap.get("Shots insidebox")),
            "shots_outside_box": _to_int(smap.get("Shots outsidebox")),
            "shots_blocked": _to_int(smap.get("Blocked Shots")),
            "gk_saves": _to_int(smap.get("Goalkeeper Saves")),
        })

    both_teams = {int(t) for t in (home_api_id, away_api_id) if t is not None}
    has_team_stats = len(both_teams) == 2 and both_teams.issubset(teams_with_stats)
    has_player_stats = len(both_teams) == 2 and both_teams.issubset(teams_with_players)

    return {
        "match_update": {
            "match_id": mid,
            "home_formation": home_formation,
            "away_formation": away_formation,
            "home_manager_id": home_manager_id,
            "away_manager_id": away_manager_id,
            "has_team_stats": has_team_stats,
            "has_player_stats": has_player_stats,
        },
        "managers": list(managers.values()),
        "team_stats": team_stats,
        "players": list(players_dim.values()),
        "player_stats": player_stats,
    }


# ------------------------------------------------------------------ casamento com silver.match
def _fixture_date(fx_item: dict) -> date | None:
    raw = (fx_item.get("fixture") or {}).get("date")
    if not raw:
        return None
    return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).date()


def _resolve_season_teams(
    con: duckdb.DuckDBPyConnection,
    competition_key: str,
    season_label: str,
    api_fixtures: list[dict],
    db_matches: list[dict],
) -> dict[int, str]:
    """Mapeia source_team_id (API-Football) -> team_id interno da temporada em silver.match.

    Usa: 1) silver.team_xref existente; 2) nome normalizado + config/team_aliases.csv;
    3) confirmação/inferência pelo calendário (data ±2 dias + placar/adversário).
    """
    season_tids = {m["home_team_id"] for m in db_matches} | {m["away_team_id"] for m in db_matches}
    if not season_tids:
        return {}

    # Nomes internos apenas dos times presentes nesta temporada
    team_rows = con.execute("SELECT team_id, name FROM silver.team").fetchall()
    name_to_tid: dict[str, str] = {}
    for tid, name in team_rows:
        if tid in season_tids and name:
            name_to_tid[norm(name)] = tid
    for alias_norm, tid in _alias_map().items():
        if tid in season_tids:
            name_to_tid[alias_norm] = tid

    # 1. Xref já salvo para esta temporada
    team_map: dict[int, str] = {}
    xref_rows = con.execute(
        "SELECT source_team_id, team_id FROM silver.team_xref WHERE source = ?",
        [SOURCE],
    ).fetchall()
    for src_tid, tid in xref_rows:
        if tid in season_tids:
            team_map[int(src_tid)] = tid

    # Coleta todos os (api_team_id, api_name) da temporada
    api_teams: dict[int, str] = {}
    for fx in api_fixtures:
        teams = fx.get("teams") or {}
        for side in ("home", "away"):
            t = teams.get(side) or {}
            if t.get("id") is not None:
                api_teams[int(t["id"])] = t.get("name") or ""

    # 2. Casamento direto por nome normalizado + aliases
    used_internal = set(team_map.values())
    for api_tid, api_name in api_teams.items():
        if api_tid in team_map:
            continue
        cand = name_to_tid.get(norm(api_name))
        if cand and cand not in used_internal:
            team_map[api_tid] = cand
            used_internal.add(cand)

    # 3. Inferência/confirmação pelo calendário para nomes que diferem entre fontes
    #    (ex.: "Atletico-MG" vs "CA Mineiro", "RB Bragantino" vs "Red Bull Bragantino")
    for _ in range(3):
        unmapped = [tid for tid in api_teams if tid not in team_map]
        if not unmapped:
            break
        progress = False
        for api_tid in unmapped:
            votes: Counter[str] = Counter()
            for fx in api_fixtures:
                teams = fx.get("teams") or {}
                h_id = (teams.get("home") or {}).get("id")
                a_id = (teams.get("away") or {}).get("id")
                if h_id != api_tid and a_id != api_tid:
                    continue
                fdate = _fixture_date(fx)
                if fdate is None:
                    continue
                goals = fx.get("goals") or {}
                hg, ag = goals.get("home"), goals.get("away")
                is_home = h_id == api_tid
                opp_api_id = a_id if is_home else h_id
                opp_internal = team_map.get(int(opp_api_id)) if opp_api_id is not None else None

                for m in db_matches:
                    if abs((fdate - m["match_date"]).days) > 2:
                        continue
                    cand_tid = m["home_team_id"] if is_home else m["away_team_id"]
                    if cand_tid in used_internal:
                        continue
                    opp_db = m["away_team_id"] if is_home else m["home_team_id"]
                    if opp_internal is not None and opp_db != opp_internal:
                        continue
                    if hg is not None and ag is not None and m["home_goals"] is not None:
                        if int(hg) != int(m["home_goals"]) or int(ag) != int(m["away_goals"]):
                            continue
                    # Peso maior quando o adversário já está casado
                    votes[cand_tid] += 3 if opp_internal is not None else 1

            if votes:
                best_tid, best_score = votes.most_common(1)[0]
                second_score = votes.most_common(2)[1][1] if len(votes) > 1 else 0
                if best_score >= 2 * second_score and best_score >= 1:
                    team_map[api_tid] = best_tid
                    used_internal.add(best_tid)
                    progress = True
        if not progress:
            break

    return team_map


def _match_fixtures_to_db(
    api_fixtures: list[dict],
    db_matches: list[dict],
    team_map: dict[int, str],
) -> tuple[dict[int, dict], list[dict]]:
    """Casa cada fixture da API com um jogo existente em silver.match (tolerância ±2 dias).

    Retorna (matched_by_api_fixture_id, unmatched_list).
    """
    by_pair: dict[tuple[str, str], list[dict]] = {}
    for m in db_matches:
        by_pair.setdefault((m["home_team_id"], m["away_team_id"]), []).append(m)

    matched: dict[int, dict] = {}
    unmatched: list[dict] = []
    used_match_ids: set[str] = set()

    for fx in api_fixtures:
        fid = int((fx.get("fixture") or {})["id"])
        fdate = _fixture_date(fx)
        teams = fx.get("teams") or {}
        h_api = (teams.get("home") or {}).get("id")
        a_api = (teams.get("away") or {}).get("id")
        h_name = (teams.get("home") or {}).get("name", "")
        a_name = (teams.get("away") or {}).get("name", "")
        h_tid = team_map.get(int(h_api)) if h_api is not None else None
        a_tid = team_map.get(int(a_api)) if a_api is not None else None

        best_m = None
        if h_tid and a_tid and fdate is not None:
            cands = [
                m for m in by_pair.get((h_tid, a_tid), [])
                if m["match_id"] not in used_match_ids
                and abs((fdate - m["match_date"]).days) <= 2
            ]
            if cands:
                cands.sort(key=lambda m: abs((fdate - m["match_date"]).days))
                best_m = cands[0]

        if best_m is not None:
            used_match_ids.add(best_m["match_id"])
            matched[fid] = {
                "match_id": best_m["match_id"],
                "home_team_id": h_tid,
                "away_team_id": a_tid,
                "home_api_id": int(h_api),
                "away_api_id": int(a_api),
                "status_short": ((fx.get("fixture") or {}).get("status") or {}).get("short", ""),
            }
        else:
            unmatched.append({
                "api_fixture_id": fid,
                "date": str(fdate or ""),
                "home_api_id": h_api,
                "home_name": h_name,
                "away_api_id": a_api,
                "away_name": a_name,
                "home_mapped": h_tid or "",
                "away_mapped": a_tid or "",
            })

    return matched, unmatched


def _write_unmatched_log(rows: list[dict], log_path: Path = UNMATCHED_LOG) -> None:
    if not rows:
        return
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "competition_key", "season_label", "api_fixture_id", "date",
        "home_api_id", "home_name", "away_api_id", "away_name",
        "home_mapped", "away_mapped",
    ]
    write_header = not log_path.exists()
    with log_path.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            w.writeheader()
        w.writerows(rows)


def ingest(
    con: duckdb.DuckDBPyConnection,
    client: ApiFootballClient,
    competition_key: str,
    league_id: int,
    seasons: list[str] | None = None,
    unmatched_log: Path = UNMATCHED_LOG,
) -> dict:
    """Ingere stats/escalações/técnicos da API-Football para jogos já existentes em silver.match."""
    from ..db import upsert

    wanted = [str(s) for s in (seasons or DEFAULT_SEASONS)]
    client.status()

    total_matched = 0
    total_updated = 0
    total_unmatched = 0
    blocked_seasons: dict[str, str] = {}
    quota_stopped = False
    single_id_mode = False

    def _apply_fixture_detail(fx_detail: dict, matched_map: dict[int, dict]) -> bool:
        fid = int((fx_detail.get("fixture") or {})["id"])
        info = matched_map.get(fid)
        if not info:
            return False
        parsed = parse_fixture(
            fx_detail,
            match_id=info["match_id"],
            team_id_map={
                info["home_api_id"]: info["home_team_id"],
                info["away_api_id"]: info["away_team_id"],
            },
        )
        mu = parsed["match_update"]
        con.execute(
            """UPDATE silver.match
               SET home_formation = ?, away_formation = ?,
                   home_manager_id = ?, away_manager_id = ?,
                   has_team_stats = ?, has_player_stats = ?
               WHERE match_id = ?""",
            [
                mu["home_formation"], mu["away_formation"],
                mu["home_manager_id"], mu["away_manager_id"],
                mu["has_team_stats"], mu["has_player_stats"],
                mu["match_id"],
            ],
        )
        for m in parsed["managers"]:
            con.execute(
                "INSERT OR IGNORE INTO silver.manager (manager_id, name) VALUES (?, ?)",
                [m["manager_id"], m["name"]],
            )
        for p in parsed["players"]:
            con.execute(
                "INSERT OR IGNORE INTO silver.player (player_id, name) VALUES (?, ?)",
                [p["player_id"], p["name"]],
            )
        upsert(con, "silver.team_match_stats", parsed["team_stats"])
        upsert(con, "silver.player_match_stats", parsed["player_stats"])
        return True

    for season in wanted:
        try:
            list_payload = client.fixtures_list(league_id, season)
        except QuotaReachedError:
            quota_stopped = True
            break

        if list_payload is None:
            blocked_seasons[season] = "HTTP 403/404"
            continue

        errs = _extract_errors(list_payload)
        if errs:
            blocked_seasons[season] = "; ".join(f"{k}: {v}" for k, v in errs.items())
            continue

        api_fixtures = list_payload.get("response") or []
        if not api_fixtures:
            continue

        rows = con.execute(
            """SELECT match_id, CAST(kickoff_utc AS DATE), home_team_id, away_team_id,
                      home_goals, away_goals
               FROM silver.match
               WHERE competition_key = ? AND season_label = ?""",
            [competition_key, season],
        ).fetchall()
        db_matches = [
            {
                "match_id": r[0], "match_date": r[1], "home_team_id": r[2],
                "away_team_id": r[3], "home_goals": r[4], "away_goals": r[5],
            }
            for r in rows
        ]

        team_map = _resolve_season_teams(con, competition_key, season, api_fixtures, db_matches)
        matched, unmatched = _match_fixtures_to_db(api_fixtures, db_matches, team_map)
        total_matched += len(matched)
        total_unmatched += len(unmatched)

        if unmatched:
            for u in unmatched:
                u["competition_key"] = competition_key
                u["season_label"] = season
            _write_unmatched_log(unmatched, unmatched_log)

        # Persiste equivalência de times confirmada pelo calendário
        xref_pairs = set()
        for info in matched.values():
            xref_pairs.add((SOURCE, info["home_api_id"], info["home_team_id"]))
            xref_pairs.add((SOURCE, info["away_api_id"], info["away_team_id"]))
        for src, src_tid, tid in sorted(xref_pairs):
            con.execute(
                "INSERT OR IGNORE INTO silver.team_xref (source, source_team_id, team_id) VALUES (?, ?, ?)",
                [src, src_tid, tid],
            )

        # Busca detalhes em lotes de até 20 fixtures encerrados (Pro).
        # No plano Free, `ids=` é bloqueado -> fallback automático para `id=` (1 fixture/chamada).
        finished_ids = sorted(
            fid for fid, info in matched.items()
            if not info["status_short"] or info["status_short"] in FINISHED_STATUSES
        )

        idx = 0
        while idx < len(finished_ids):
            if not single_id_mode:
                chunk = finished_ids[idx : idx + 20]
                try:
                    detail_payload = client.fixtures_by_ids(chunk)
                except QuotaReachedError:
                    quota_stopped = True
                    break
                if not detail_payload:
                    idx += len(chunk)
                    continue
                d_errs = _extract_errors(detail_payload)
                if d_errs:
                    err_text = "; ".join(f"{k}: {v}" for k, v in d_errs.items())
                    if "ids" in err_text.lower():
                        single_id_mode = True
                        continue  # refaz este mesmo índice usando ?id=<fid>
                    blocked_seasons[season] = err_text
                    break
                for fx_detail in detail_payload.get("response") or []:
                    if _apply_fixture_detail(fx_detail, matched):
                        total_updated += 1
                idx += len(chunk)
            else:
                fid = finished_ids[idx]
                try:
                    detail_payload = client.fixture_by_id(fid)
                except QuotaReachedError:
                    quota_stopped = True
                    break
                if detail_payload:
                    d_errs = _extract_errors(detail_payload)
                    if d_errs:
                        blocked_seasons[season] = "; ".join(f"{k}: {v}" for k, v in d_errs.items())
                        break
                    for fx_detail in detail_payload.get("response") or []:
                        if _apply_fixture_detail(fx_detail, matched):
                            total_updated += 1
                idx += 1

        if quota_stopped:
            break

    return {
        "matched": total_matched,
        "updated": total_updated,
        "unmatched": total_unmatched,
        "blocked_seasons": blocked_seasons,
        "requests_used": client.requests_used,
        "daily_used": client.daily_used,
        "daily_limit": client.daily_limit,
        "quota_stopped": quota_stopped,
    }
