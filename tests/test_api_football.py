"""API-Football: parsing puro, cache em bronze, casamento sem duplicar silver.match (sem internet)."""
import json
from datetime import datetime
from pathlib import Path

from futpred import db
from futpred.sources import api_football as apif

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "api_football_fixture.json"


def _load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_parse_fixture():
    fx = _load_fixture()
    parsed = apif.parse_fixture(
        fx,
        match_id="fdo:999001",
        team_id_map={118: "fdo:1777", 144: "fdo:3988"},
    )

    mu = parsed["match_update"]
    assert mu["match_id"] == "fdo:999001"
    assert mu["home_formation"] == "4-3-1-2"
    assert mu["away_formation"] == "4-2-3-1"
    assert mu["home_manager_id"] == "apif:501"
    assert mu["away_manager_id"] == "apif:502"
    assert mu["has_team_stats"] is True
    assert mu["has_player_stats"] is True

    # Managers
    assert {m["manager_id"]: m["name"] for m in parsed["managers"]} == {
        "apif:501": "Rogerio Ceni",
        "apif:502": "Anderson Gomes",
    }

    # Team match stats (period='ALL', colunas novas + somas dos jogadores + NULLs preservados)
    by_team = {r["team_id"]: r for r in parsed["team_stats"]}
    assert set(by_team) == {"fdo:1777", "fdo:3988"}
    bahia = by_team["fdo:1777"]
    assert bahia["period"] == "ALL" and bahia["is_home"] is True
    assert bahia["possession_pct"] == 48.0
    assert bahia["shots"] == 17 and bahia["shots_on_target"] == 5
    assert bahia["shots_inside_box"] == 13 and bahia["shots_outside_box"] == 4
    assert bahia["shots_blocked"] == 6 and bahia["gk_saves"] == 2
    assert bahia["passes"] == 312 and bahia["passes_accurate"] == 248
    assert bahia["expected_goals"] == 2.98
    assert bahia["red_cards"] is None  # null da API vira NULL, não zero
    assert bahia["tackles"] == 4 and bahia["interceptions"] == 2
    assert bahia["penalties_scored"] == 1 and bahia["penalties_missed"] == 0
    assert bahia["big_chances"] is None and bahia["long_balls"] is None and bahia["crosses"] is None

    acg = by_team["fdo:3988"]
    assert acg["is_home"] is False
    assert acg["penalties_missed"] == 1 and acg["tackles"] == 1 and acg["interceptions"] == 1

    # Player match stats
    p_by_id = {r["player_id"]: r for r in parsed["player_stats"]}
    gilberto = p_by_id["apif:1001"]
    assert gilberto["team_id"] == "fdo:1777"
    assert gilberto["is_starter"] is True and gilberto["minutes"] == 90
    assert gilberto["position_played"] == "D" and gilberto["rating"] == 7.7
    assert gilberto["passes_total"] == 35 and gilberto["passes_accurate"] == 31 and gilberto["key_passes"] == 2
    assert gilberto["shots_on_target"] == 1 and gilberto["shots_off_target"] == 2
    assert gilberto["dribbles_attempted"] == 2 and gilberto["dribbles_won"] == 1
    assert gilberto["tackles"] == 4 and gilberto["interceptions"] == 2
    assert gilberto["fouls_suffered"] == 3 and gilberto["fouls_committed"] == 1
    assert gilberto["goals"] == 1 and gilberto["assists"] == 1
    assert gilberto["ball_recoveries"] is None and gilberto["errors_lead_to_shot"] is None
    assert gilberto["errors_lead_to_goal"] is None and gilberto["shots_blocked"] is None

    # Reserva que não entrou -> minutes = 0, demais estatísticas NULL
    sub = p_by_id["apif:1003"]
    assert sub["minutes"] == 0
    assert sub["is_starter"] is False
    assert sub["rating"] is None and sub["yellow_cards"] is None and sub["passes_total"] is None


class _Resp:
    def __init__(self, status, payload, headers=None):
        self.status_code = status
        self._p = payload
        self.headers = headers or {}
        self.text = "" if payload is None else json.dumps(payload)

    def json(self):
        return self._p


class _Session:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, timeout=None):
        path = url.split("api-sports.io", 1)[1]
        self.calls.append(path)
        return _Resp(*self.routes.get(path, (404, None)))


def test_ingest_cache_match_no_duplicates_and_unmatched(tmp_path):
    con = db.connect(":memory:")
    # Pré-popula silver.team e silver.match (1 jogo existente de 2024)
    db.upsert(con, "silver.team", [
        {"team_id": "fdo:1777", "name": "EC Bahia"},
        {"team_id": "fdo:3988", "name": "AC Goianiense"},
    ])
    db.upsert(con, "silver.match", [{
        "match_id": "fdo:999001",
        "source": "football-data.org",
        "competition_key": "BRA_A",
        "season_label": "2024",
        "kickoff_utc": datetime(2024, 12, 8, 19, 0),
        "home_team_id": "fdo:1777",
        "away_team_id": "fdo:3988",
        "home_goals": 2,
        "away_goals": 0,
        "status": "finished",
        "winner_code": 1,
    }])

    fx = _load_fixture()
    unmatched_fx = {
        "fixture": {"id": 9999999, "date": "2024-12-01T19:00:00+00:00", "status": {"short": "FT"}},
        "teams": {
            "home": {"id": 9991, "name": "Time Inexistente A"},
            "away": {"id": 9992, "name": "Time Inexistente B"},
        },
        "goals": {"home": 1, "away": 1},
    }

    sess = _Session({
        "/status": (200, {"response": {"requests": {"current": 5, "limit_day": 100}}}),
        "/fixtures?league=71&season=2026": (
            200, {"errors": {"plan": "Free plans do not have access to this season"}, "response": []},
        ),
        "/fixtures?league=71&season=2024": (
            200, {"errors": [], "response": [fx, unmatched_fx]},
            {"x-ratelimit-requests-limit": "100", "x-ratelimit-requests-remaining": "94"},
        ),
        "/fixtures?ids=1180727": (
            200, {"errors": [], "response": [fx]},
            {"x-ratelimit-requests-limit": "100", "x-ratelimit-requests-remaining": "93"},
        ),
    })

    unmatched_csv = tmp_path / "apif_sem_par.csv"
    client = apif.ApiFootballClient(con, key="x", min_interval=0, session=sess)
    res = apif.ingest(con, client, "BRA_A", 71, seasons=["2026", "2024"], unmatched_log=unmatched_csv)

    assert res["matched"] == 1
    assert res["updated"] == 1
    assert res["unmatched"] == 1
    assert "2026" in res["blocked_seasons"]
    assert unmatched_csv.exists() and "9999999" in unmatched_csv.read_text(encoding="utf-8")

    # Regra nº 1: NENHUMA linha nova em silver.match; existente foi atualizada
    matches = con.execute(
        "SELECT match_id, home_formation, away_formation, home_manager_id, has_team_stats, has_player_stats FROM silver.match"
    ).fetchall()
    assert matches == [("fdo:999001", "4-3-1-2", "4-2-3-1", "apif:501", True, True)]

    # Regra nº 2: silver.team_xref populada sem sobrescrever silver.team
    xref = con.execute(
        "SELECT source, source_team_id, team_id FROM silver.team_xref ORDER BY source_team_id"
    ).fetchall()
    assert xref == [("api-football", 118, "fdo:1777"), ("api-football", 144, "fdo:3988")]

    # Fatos gravados
    assert con.execute("SELECT count(*) FROM silver.team_match_stats WHERE match_id='fdo:999001'").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM silver.player_match_stats WHERE match_id='fdo:999001'").fetchone()[0] == 4

    # Segunda execução (idempotente + cache em bronze): zero chamadas extras para 2024
    calls_before = len(sess.calls)
    res2 = apif.ingest(con, client, "BRA_A", 71, seasons=["2024"], unmatched_log=unmatched_csv)
    assert res2["matched"] == 1 and res2["updated"] == 1
    # Apenas /status foi chamado de novo; lista e detalhes vieram do cache em bronze
    new_calls = sess.calls[calls_before:]
    assert new_calls == ["/status"]
    assert con.execute("SELECT count(*) FROM silver.match").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM silver.team_match_stats").fetchone()[0] == 2


def test_ingest_fallback_to_single_id_on_free_plan(tmp_path):
    con = db.connect(":memory:")
    db.upsert(con, "silver.team", [
        {"team_id": "fdo:1777", "name": "EC Bahia"},
        {"team_id": "fdo:3988", "name": "AC Goianiense"},
    ])
    db.upsert(con, "silver.match", [{
        "match_id": "fdo:999001", "source": "football-data.org",
        "competition_key": "BRA_A", "season_label": "2024",
        "kickoff_utc": datetime(2024, 12, 8, 19, 0),
        "home_team_id": "fdo:1777", "away_team_id": "fdo:3988",
        "home_goals": 2, "away_goals": 0, "status": "finished", "winner_code": 1,
    }])
    fx = _load_fixture()
    sess = _Session({
        "/status": (200, {"response": {"requests": {"current": 10, "limit_day": 100}}}),
        "/fixtures?league=71&season=2024": (200, {"errors": [], "response": [fx]}),
        "/fixtures?ids=1180727": (
            200, {"errors": {"plan": "Free plans do not have access to the Ids parameter."}, "response": []},
        ),
        "/fixtures?id=1180727": (200, {"errors": [], "response": [fx]}),
    })
    client = apif.ApiFootballClient(con, key="x", min_interval=0, session=sess)
    res = apif.ingest(con, client, "BRA_A", 71, seasons=["2024"], unmatched_log=tmp_path / "u.csv")
    assert res["matched"] == 1 and res["updated"] == 1
    assert "/fixtures?id=1180727" in sess.calls
    assert con.execute("SELECT has_team_stats, has_player_stats FROM silver.match").fetchone() == (True, True)
