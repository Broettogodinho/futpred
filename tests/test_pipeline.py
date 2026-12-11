import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from futpred import db, model
from futpred import parse_sofascore as P
from futpred.pipeline import ingest_event, season_start_year
from futpred.sources.footballdata import link_odds_to_matches, norm

FIX = json.loads((Path(__file__).parent / "fixtures" / "sofascore_event.json").read_text())
COMP = {"key": "BRA_A", "format": "league"}


class FakeClient:
    """Devolve as fixtures no lugar da API."""
    def event_statistics(self, _): return FIX["statistics"]
    def event_lineups(self, _): return FIX["lineups"]
    def event_incidents(self, _): return FIX["incidents"]
    def event_managers(self, _): return FIX["managers"]


@pytest.fixture
def con():
    return db.connect(":memory:")


def test_parse_team_stats():
    rows = P.parse_team_stats(FIX["event"], FIX["statistics"], FIX["incidents"])
    home, away = rows
    assert home["possession_pct"] == 55 and away["shots"] == 8
    assert home["shots_on_target"] == 6 and home["big_chances"] == 3
    assert home["long_balls"] == 45 and home["long_balls_accurate"] == 20
    assert home["expected_goals"] == pytest.approx(1.84)
    assert home["penalties_scored"] == 1 and away["penalties_missed"] == 1
    assert home["tackles"] is None  # ausente no JSON -> NULL, não 0


def test_parse_team_stats_by_period():
    first = P.parse_team_stats(FIX["event"], FIX["statistics"], FIX["incidents"], "1ST")
    assert first[0]["period"] == "1ST" and first[0]["possession_pct"] == 60
    assert "penalties_scored" not in first[0]          # pênalti só no jogo todo
    assert P.parse_team_stats(FIX["event"], FIX["statistics"], None, "2ND") == []


def test_parse_lineups_cards_and_absences():
    players, stats, absences = P.parse_lineups(FIX["event"], FIX["lineups"], FIX["incidents"])
    by = {s["player_id"]: s for s in stats}
    assert by["sofa:10"]["goals"] == 2 and by["sofa:10"]["is_starter"]
    assert by["sofa:11"]["is_starter"] is False and by["sofa:11"]["minutes"] == 0
    assert by["sofa:20"]["yellow_cards"] == 2 and by["sofa:20"]["red_cards"] == 1
    reasons = {a["player_id"]: a["reason"] for a in absences}
    assert reasons == {"sofa:12": "injury", "sofa:21": "suspension"}
    assert len(players) == 5


def test_ingest_and_gold_views(con):
    ingest_event(con, FakeClient(), FIX["event"], COMP, "2024")
    periods = con.execute("SELECT DISTINCT period FROM silver.team_match_stats ORDER BY 1").fetchall()
    assert periods == [("1ST",), ("ALL",)]
    ts = con.execute("SELECT * FROM silver.team_season WHERE team_id='sofa:1963'").df().iloc[0]
    assert ts.gols_marcados == 2 and ts.gols_sofridos == 1
    assert ts.chutes_concedidos == 8 and ts.escanteios_contra == 3
    assert ts.impedimentos_cometidos == 2 and ts.impedimentos_provocados == 4
    assert ts.penaltis_a_favor == 1 and ts.penaltis_contra == 1
    ps = con.execute("SELECT * FROM silver.player_season WHERE player_id='sofa:20'").df().iloc[0]
    assert ps.passes_errados == 6 and ps.erros_defensivos == 1 and ps.passes_para_gol == 1
    ab = con.execute("SELECT * FROM silver.player_absences WHERE player_id='sofa:12'").df().iloc[0]
    assert ab.jogos_perdidos_lesao == 1
    # reserva que não entrou não conta como jogo
    assert con.execute("SELECT count(*) FROM silver.player_season WHERE player_id='sofa:11'"
                       ).fetchone()[0] == 0


def test_season_label():
    assert season_start_year("2024") == 2024
    assert season_start_year("24/25") == 2024


def test_name_normalization_keeps_state():
    assert norm("Atlético-MG") != norm("Athletico-PR")
    assert norm("Grêmio") == "gremio"


# ------------------------------------------------------- modelo (sintético)
def _synthetic_league(con, seasons=range(2016, 2022), n_teams=16, seed=0):
    """Liga artificial com força real por time -> o modelo deve aprender algo."""
    rng = np.random.default_rng(seed)
    strength = rng.normal(0, 0.6, n_teams)
    t0 = pd.Timestamp("2016-05-01")
    k = 0
    for s in seasons:
        strength = 0.8 * strength + rng.normal(0, 0.15, n_teams)
        day = 0
        for h in range(n_teams):
            for a in range(n_teams):
                if h == a:
                    continue
                lam_h = np.exp(0.25 + strength[h] - strength[a] * 0.8)
                lam_a = np.exp(0.0 + strength[a] - strength[h] * 0.8)
                hg, ag = rng.poisson(lam_h), rng.poisson(lam_a)
                k += 1
                ev = {"id": k, "startTimestamp": int((t0 + pd.Timedelta(days=365 * (s - 2016) + day)
                                                      ).timestamp()),
                      "status": {"type": "finished"}, "roundInfo": {"round": 1},
                      "homeTeam": {"id": h}, "awayTeam": {"id": a},
                      "homeScore": {"current": int(hg)}, "awayScore": {"current": int(ag)}}
                day += 1 if k % 6 == 0 else 0
                db.upsert(con, "silver.match", [P.parse_event(ev, "SYN", str(s))])
                sot = lambda lam: int(rng.poisson(lam * 3))
                db.upsert(con, "silver.team_match_stats", [
                    {"match_id": f"sofa:{k}", "team_id": f"sofa:{h}", "is_home": True,
                     "shots_on_target": sot(lam_h), "big_chances": int(rng.poisson(lam_h * 1.5))},
                    {"match_id": f"sofa:{k}", "team_id": f"sofa:{a}", "is_home": False,
                     "shots_on_target": sot(lam_a), "big_chances": int(rng.poisson(lam_a * 1.5))},
                ])


def test_backtest_beats_frequency_baseline(con):
    _synthetic_league(con)
    rows = model.run_backtest(con, "SYN", test_seasons=2, verbose=True)
    for r in rows:
        assert r["elo+forma"]["log_loss"] < r["frequencia"]["log_loss"]
    # nenhuma linha de treino pode conter o resultado do próprio jogo
    df = model.build_dataset(con, "SYN")
    assert pd.isna(df.iloc[0]["h_gols_pro_m5"]) and df.iloc[0]["elo_diff"] == 0


def test_odds_link(con, tmp_path):
    from futpred.sources.footballdata import load_new_league
    ingest_event(con, FakeClient(), FIX["event"], COMP, "2024")
    csv = tmp_path / "BRA.csv"
    csv.write_text("Country,League,Season,Date,Time,Home,Away,HG,AG,Res,PSCH,PSCD,PSCA\n"
                   "Brazil,Serie A,2024,27/04/2024,20:00,Palmeiras,Flamengo RJ,2,1,H,2.1,3.3,3.6\n"
                   "Brazil,Serie A,2015,01/05/2015,20:00,Palmeiras,Santos,0,0,D,2.0,3.0,4.0\n")
    assert load_new_league(con, "BRA", 2016, str(csv)) == 1   # 2015 filtrado
    n, unmatched = link_odds_to_matches(con, "BRA_A", "BRA")
    assert n == 0 and unmatched == ["Flamengo RJ"]   # vai para team_aliases.csv


def test_odds_link_with_alias(con, tmp_path, monkeypatch):
    from futpred.sources import footballdata as fd
    alias = tmp_path / "aliases.csv"
    alias.write_text("footballdata_name,team_id\nFlamengo RJ,sofa:1981\n")
    monkeypatch.setattr(fd, "ALIASES", alias)
    ingest_event(con, FakeClient(), FIX["event"], COMP, "2024")
    csv = tmp_path / "BRA.csv"
    csv.write_text("Country,League,Season,Date,Time,Home,Away,HG,AG,Res,PSCH,PSCD,PSCA\n"
                   "Brazil,Serie A,2024,27/04/2024,20:00,Palmeiras,Flamengo RJ,2,1,H,2.1,3.3,3.6\n")
    fd.load_new_league(con, "BRA", 2016, str(csv))
    n, unmatched = fd.link_odds_to_matches(con, "BRA_A", "BRA")
    assert n == 1 and unmatched == []


def test_odds_best_column_per_row_and_load_matches(con, tmp_path, monkeypatch):
    from futpred.sources import footballdata as fd
    monkeypatch.setattr(fd, "ALIASES", tmp_path / "sem_aliases.csv")
    ingest_event(con, FakeClient(), FIX["event"], COMP, "2024")   # 2024 vem do Sofascore
    csv = tmp_path / "BRA.csv"
    csv.write_text(
        "Country,League,Season,Date,Time,Home,Away,HG,AG,Res,PSCH,PSCD,PSCA,AvgCH,AvgCD,AvgCA\n"
        "Brazil,Serie A,2023,10/05/2023,20:00,Palmeiras,Santos,2,0,H,1.8,3.5,4.5,1.7,3.4,4.4\n"
        "Brazil,Serie A,2023,17/05/2023,20:00,Santos,Avai,1,1,D,,,,2.2,3.1,3.3\n"
        "Brazil,Serie A,2024,27/04/2024,20:00,Palmeiras,Flamengo RJ,2,1,H,2.1,3.3,3.6,2.0,3.2,3.5\n")
    fd.load_new_league(con, "BRA", 2016, str(csv))
    odds = con.execute("SELECT home_name, odds_home FROM silver.match_odds ORDER BY match_date").fetchall()
    assert odds[0][1] == 1.8 and odds[1][1] == 2.2   # Pinnacle quando há; senão média

    loaded = fd.load_matches(con, "BRA_A", "BRA", min_other=1)
    assert loaded == {"2023": 2}                      # 2024 já tem fonte própria
    pal = con.execute("SELECT home_team_id FROM silver.match WHERE source='sofascore'").fetchone()[0]
    ids = con.execute("""SELECT home_team_id, away_team_id FROM silver.match
                         WHERE source='football-data' ORDER BY kickoff_utc""").fetchall()
    assert ids[0][0] == pal                           # mesmo id do Palmeiras: Elo contínuo
    assert ids[1] == ("fdc:santos", "fdc:avai")
    linked = con.execute("SELECT count(match_id) FROM silver.match_odds WHERE season_label='2023'")
    assert linked.fetchone()[0] == 2
    src = model.season_sources(con, "BRA_A").set_index("season_label")["source"].to_dict()
    assert src == {"2023": "football-data", "2024": "sofascore"}


def test_raw_csv_kept_in_bronze_with_versions(con, tmp_path):
    from futpred.sources import footballdata as fd
    csv = tmp_path / "BRA.csv"
    v1 = ("Country,League,Season,Date,Time,Home,Away,HG,AG,Res,PSCH,PSCD,PSCA\n"
          "Brazil,Serie A,2015,01/05/2015,20:00,Palmeiras,Santos,0,0,D,2.0,3.0,4.0\n"
          "Brazil,Serie A,2024,27/04/2024,20:00,Palmeiras,Flamengo RJ,2,1,H,2.1,3.3,3.6\n")
    csv.write_text(v1)
    fd.load_new_league(con, "BRA", 2016, str(csv))
    fd.load_new_league(con, "BRA", 2016, str(csv))            # mesmo conteúdo: não duplica
    assert con.execute("SELECT count(*) FROM bronze.raw_file").fetchone()[0] == 1
    # bronze guarda o arquivo inteiro (inclusive 2015, filtrado no silver), tudo como texto
    raw = con.execute("SELECT Season, PSCH FROM bronze.footballdata_csv_bra ORDER BY Season").fetchall()
    assert raw == [("2015", "2.0"), ("2024", "2.1")]

    csv.write_text(v1.replace("2.1,3.3,3.6", "2.2,3.3,3.5"))  # o site corrigiu uma odd
    fd.load_new_league(con, "BRA", 2016, str(csv))
    versions = con.execute("SELECT content FROM bronze.raw_file ORDER BY fetched_at").fetchall()
    assert len(versions) == 2 and "2.1,3.3,3.6" in versions[0][0]   # original preservado
    assert con.execute("SELECT odds_home FROM silver.match_odds").fetchone()[0] == 2.2
