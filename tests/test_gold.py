"""Camadas: gold só com tabelas finais; silver conformado (um jogo real = uma linha)."""
import duckdb
import pytest

from futpred import db, demo, gold


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = demo.build(tmp_path_factory.mktemp("g") / "demo.duckdb")
    c = db.connect(path)
    gold.build(c)
    yield c
    c.close()


def test_gold_has_only_tables(con):
    kinds = con.execute("""SELECT DISTINCT table_type FROM information_schema.tables
                           WHERE table_schema = 'gold'""").fetchall()
    assert kinds == [("BASE TABLE",)]
    names = {r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='gold'").fetchall()}
    assert {"standings", "titles", "points_curve", "team_halves", "head_to_head"} <= names


def test_intermediate_views_live_in_silver(con):
    views = {r[0] for r in con.execute("""SELECT table_name FROM information_schema.tables
                                          WHERE table_schema='silver' AND table_type='VIEW'""").fetchall()}
    assert {"team_match_period", "team_match_style", "team_season_style"} <= views


def test_duplicate_match_blocks_gold(con):
    con.execute("""CREATE TEMP TABLE m1 AS SELECT * FROM silver.match LIMIT 1""")
    con.execute("UPDATE m1 SET match_id = match_id || ':outra_fonte', source = 'outra'")
    con.execute("INSERT INTO silver.match SELECT * FROM m1")
    try:
        with pytest.raises(ValueError, match="duplicados"):
            gold.build(con)
    finally:
        con.execute("DELETE FROM silver.match WHERE match_id LIKE '%:outra_fonte'")
