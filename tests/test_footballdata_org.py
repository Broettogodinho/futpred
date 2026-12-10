"""football-data.org: parsing, cache e modelo com forma só por gols (sem internet)."""
import json
import random

from futpred import db, model
from futpred.sources import footballdata_org as fdo


def _match(mid, day, home, away, hg, ag, season="2025", status="FINISHED", matchday=1):
    winner = "HOME_TEAM" if hg > ag else "AWAY_TEAM" if hg < ag else "DRAW"
    return {
        "id": mid, "utcDate": f"{season}-{day}T21:30:00Z", "status": status,
        "matchday": matchday, "stage": "REGULAR_SEASON", "area": {"code": "BRA"},
        "season": {"startDate": f"{season}-03-29"},
        "homeTeam": {"id": home, "name": f"Time {home}"},
        "awayTeam": {"id": away, "name": f"Time {away}"},
        "score": {"winner": winner if status == "FINISHED" else None,
                  "fullTime": {"home": hg, "away": ag}, "halfTime": {"home": 0, "away": 0}},
    }


def test_parse_matches():
    payload = {"matches": [_match(1, "04-01", 10, 20, 2, 1),
                           _match(2, "04-08", 20, 10, 0, 0, status="SCHEDULED")]}
    teams, matches = fdo.parse_matches(payload, "BRA_A")
    assert {t["team_id"] for t in teams} == {"fdo:10", "fdo:20"}
    m1, m2 = matches
    assert m1["match_id"] == "fdo:1" and m1["season_label"] == "2025"
    assert (m1["home_goals"], m1["away_goals"], m1["winner_code"]) == (2, 1, 1)
    assert m1["status"] == "finished" and not m1["is_knockout"]
    assert m2["status"] == "scheduled" and m2["home_goals"] is None


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._p, self.headers, self.text = status, payload, {}, ""

    def json(self):
        return self._p


class _Session:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, timeout=None):
        self.calls.append(url)
        path = url.split("/v4", 1)[1]
        return _Resp(*self.routes.get(path, (404, None)))


def test_ingest_cache_and_unavailable_season():
    con = db.connect(":memory:")
    payload = {"matches": [_match(1, "04-01", 10, 20, 2, 1, season="2024")]}
    sess = _Session({
        "/competitions/BSA": (200, {"seasons": [{"startDate": "2025-03-29"},
                                                {"startDate": "2024-04-13"},
                                                {"startDate": "2022-04-09"}]}),
        "/competitions/BSA/matches?season=2024": (200, payload),
        "/competitions/BSA/matches?season=2025": (200, {"matches": []}),
        "/competitions/BSA/matches?season=2022": (403, None),  # fora do plano grátis
    })
    client = fdo.FootballDataOrgClient(con, key="x", min_interval=0, session=sess)
    res = fdo.ingest(con, client, "BRA_A", "BSA")
    assert res == {"2022": 0, "2024": 1, "2025": 0}
    n_calls = len(sess.calls)
    fdo.ingest(con, client, "BRA_A", "BSA", seasons=["2024"])
    # 2024 já está no cache: só a lista de temporadas é pedida de novo
    assert len(sess.calls) == n_calls + 1
    cached = con.execute("SELECT payload FROM bronze.raw_payload WHERE endpoint LIKE '%2024'").fetchone()
    assert json.loads(cached[0]) == payload
    # bronze legível: 1 linha por jogo, campos originais da API
    raw = con.execute("SELECT id, home_team_name, ft_home, ft_away, status FROM bronze.fdo_match_raw")
    assert raw.fetchall() == [(1, "Time 10", 2, 1, "FINISHED")]


def test_model_uses_goals_only_form_without_stats():
    con = db.connect(":memory:")
    rng = random.Random(7)
    ms, mid = [], 0
    for season in ("2023", "2024", "2025"):
        for rnd in range(1, 11):
            for h, a in ((1, 2), (3, 4)):
                mid += 1
                home, away = (h, a) if rnd % 2 else (a, h)
                ms.append(_match(mid, f"{4 + rnd // 4:02d}-{10 + rnd % 4 * 4:02d}", home, away,
                                 rng.randint(0, 3), rng.randint(0, 3), season=season,
                                 matchday=rnd))
    _, matches = fdo.parse_matches({"matches": ms}, "BRA_A")
    db.upsert(con, "silver.match", matches)
    df = model.build_dataset(con, "BRA_A")
    assert len(df) == len(ms)
    assert "d_gols_pro_m5" in df.columns and "d_pontos_m5" in df.columns
    assert not any(c.startswith("d_shots") for c in df.columns)
    rows = model.run_backtest(con, "BRA_A", test_seasons=1, verbose=False)
    assert rows[0]["temporada"] == "2025"
