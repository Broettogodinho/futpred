"""Carregador do dataset Transfermarkt (CSV mínimo gerado no teste, sem internet)."""
import gzip
from datetime import datetime

import pytest

from futpred import db
from futpred.sources import transfermarkt as tm


def _csv(path, header, rows):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write(",".join(header) + "\n")
        for r in rows:
            f.write(",".join("" if v is None else str(v) for v in r) + "\n")


@pytest.fixture()
def con(tmp_path):
    c = db.connect(tmp_path / "t.duckdb")
    c.execute("INSERT INTO silver.team (team_id, name) VALUES ('fdo:A','Alfa'),('fdo:B','Beta'),('fdo:C','Gama')")
    jogos = [("2025-04-01", "fdo:A", "fdo:B", 2, 1), ("2025-04-08", "fdo:B", "fdo:C", 0, 0),
             ("2025-04-15", "fdo:C", "fdo:A", 1, 3), ("2025-04-22", "fdo:B", "fdo:A", 1, 1),
             ("2025-04-29", "fdo:A", "fdo:C", 2, 2), ("2025-05-06", "fdo:C", "fdo:B", 0, 1)]
    for i, (d, h, a, hg, ag) in enumerate(jogos):
        c.execute("""INSERT INTO silver.match (match_id, source, competition_key, season_label,
                     kickoff_utc, home_team_id, away_team_id, home_goals, away_goals)
                     VALUES (?, 'fdo', 'BRA_A', '2025', ?, ?, ?, ?, ?)""",
                  [f"m{i}", datetime.fromisoformat(d + "T22:00:00"), h, a, hg, ag])
    ids = {"fdo:A": 10, "fdo:B": 20, "fdo:C": 30}
    d = tmp_path / "csv"
    d.mkdir()
    # TM registra a data local: um dia depois (UTC 22h ≈ local 19h, aqui +1 para testar a folga)
    _csv(d / "games.csv.gz", ["game_id", "competition_id", "date", "home_club_id", "away_club_id",
                              "home_club_goals", "away_club_goals"],
         [(i, "BRA1", f"2025-{dt[5:7]}-{int(dt[8:]) + 1:02d}", ids[h], ids[a], hg, ag)
          for i, (dt, h, a, hg, ag) in enumerate(jogos)])
    _csv(d / "clubs.csv.gz", ["club_id", "name", "domestic_competition_id"],
         [(10, "Alfa FC", "BRA1"), (20, "Beta EC", "BRA1"), (30, "Gama SC", "BRA1"), (99, "Europa", "GB1")])
    _csv(d / "players.csv.gz", ["player_id", "name", "date_of_birth", "height_in_cm", "foot", "sub_position",
                                "current_club_id", "current_club_domestic_competition_id",
                                "market_value_in_eur", "contract_expiration_date", "agent_name"],
         [(1, "Atleta Um", "2000-01-01", 180, "right", "Centre-Back", 10, "BRA1", 5000000, "2027-12-31", "Agência X"),
          (2, "Atleta Dois", "1999-05-05", 175, "left", "Left Winger", 99, "GB1", 20000000, "2028-06-30", None),
          (3, "Fora do Escopo", "1995-01-01", 170, "right", "Goalkeeper", 99, "GB1", 1000000, None, None)])
    _csv(d / "player_valuations.csv.gz", ["player_id", "date", "market_value_in_eur", "current_club_id",
                                          "player_club_domestic_competition_id"],
         [(1, "2024-06-01", 3000000, 10, "BRA1"), (1, "2025-06-01", 5000000, 10, "BRA1"),
          (3, "2025-06-01", 1000000, 99, "GB1")])
    _csv(d / "transfers.csv.gz", ["player_id", "transfer_date", "from_club_id", "to_club_id",
                                  "from_club_name", "to_club_name", "transfer_fee"],
         [(2, "2025-01-15", 20, 99, "Beta", "Europa", 15000000),
          (1, "2023-01-10", 30, 10, "Gama", "Alfa", 0)])
    yield c, d
    c.close()


def test_clubs_matched_by_games_not_names(con):
    c, d = con
    stats = tm.load(c, d, verbose=False)
    xref = dict(c.execute("SELECT source_team_id, team_id FROM silver.team_xref "
                          "WHERE source='transfermarkt'").fetchall())
    assert xref == {10: "fdo:A", 20: "fdo:B", 30: "fdo:C"}
    assert stats["clubes_casados"] == 3
    assert c.execute("SELECT transfermarkt_id FROM silver.team WHERE team_id='fdo:B'").fetchone()[0] == 20


def test_scope_snapshots_and_transfers(con):
    c, d = con
    tm.load(c, d, verbose=False)
    players = {r[0] for r in c.execute("SELECT player_id FROM silver.player").fetchall()}
    assert players == {"tm:1", "tm:2"}  # 3 nunca passou por clube do Brasileirão
    snaps = c.execute("""SELECT snapshot_date, team_id, market_value_eur, agent FROM silver.player_snapshot
                         WHERE player_id='tm:1' ORDER BY snapshot_date""").fetchall()
    # a foto atual cai na data do último valor (dado mais recente) e se funde com ele
    assert [s[2] for s in snaps] == [3000000, 5000000]
    assert snaps[-1][1] == "fdo:A" and snaps[-1][3] == "Agência X"
    tr = dict(c.execute("""SELECT player_id, (from_team_id, to_team_id, transfer_type, fee_eur)
                           FROM silver.player_transfer""").fetchall())
    assert tr["tm:2"] == ("fdo:B", "tm:99", "transfer", 15000000)
    assert tr["tm:1"] == ("fdo:C", "fdo:A", "other", 0)


def test_reload_is_idempotent(con):
    c, d = con
    tm.load(c, d, verbose=False)
    first = c.execute("SELECT count(*) FROM silver.player_snapshot").fetchone()[0]
    tm.load(c, d, verbose=False)
    assert c.execute("SELECT count(*) FROM silver.player_snapshot").fetchone()[0] == first
    assert c.execute("SELECT count(*) FROM silver.team_xref").fetchone()[0] == 3
