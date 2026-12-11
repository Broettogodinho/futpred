"""Camada de publicação: o export só pode ter análise, e o site público roda sobre ele."""
import textwrap
from pathlib import Path

import duckdb
import pytest

from futpred import demo, export, gold

APP_DIR = Path(__file__).parents[1] / "app"

# colunas que caracterizam dado bruto — nunca podem aparecer no export
FORBIDDEN = {
    "payload", "endpoint", "passes_total", "passes_accurate", "key_passes", "shots_on_target",
    "tackles", "interceptions", "ball_recoveries", "market_value_eur", "contract_until",
    "joined_date", "agent", "transfer_type", "fee_eur", "from_team_name", "to_team_name",
    "possession_pct", "expected_goals", "big_chances", "corners", "is_starter", "rating",
    "home_formation", "away_formation", "reason",
}
ALLOWED_TABLES = {
    "competition", "season", "team", "standings", "titles", "points_curve", "team_profile",
    "coach_profile", "coach_by_club", "answer_vs_style", "answer_own_style",
    "answer_score_state", "player_percentiles", "model_predictions", "meta",
    "team_halves", "head_to_head", "team_strength", "scoreline_params",
}


@pytest.fixture(scope="module")
def pub(tmp_path_factory):
    d = tmp_path_factory.mktemp("pub")
    src = demo.build(d / "demo.duckdb")
    out = d / "publico.duckdb"
    export.export(src, out)
    return out


def test_export_has_only_analysis(pub):
    con = duckdb.connect(str(pub), read_only=True)
    cols = con.execute("""SELECT table_schema, table_name, column_name
                          FROM information_schema.columns""").fetchall()
    schemas = {s for s, _, _ in cols}
    tables = {t for _, t, _ in cols}
    assert schemas == {"main"}, f"schemas inesperados: {schemas}"
    assert tables <= ALLOWED_TABLES, f"tabela fora da lista: {tables - ALLOWED_TABLES}"
    leaked = {(t, c) for _, t, c in cols if c in FORBIDDEN}
    assert not leaked, f"dado bruto no export: {leaked}"


def test_percentiles_are_0_100_and_min_minutes(pub):
    con = duckdb.connect(str(pub), read_only=True)
    lo, hi, mins = con.execute(
        'SELECT min("Desarmes"), max("Desarmes"), min(minutos) FROM player_percentiles').fetchone()
    assert 0 <= lo and hi <= 100 and mins >= gold.MIN_MINUTES


def test_answers_consistent_with_standings(pub):
    """Soma de jogos por 'Fechado?' = jogos de liga do time (mando todos, temporada)."""
    con = duckdb.connect(str(pub), read_only=True)
    a = con.execute("""SELECT team_id, temporada, sum(jogos) FROM answer_vs_style
                       WHERE mando='todos' AND dimensao='Fechado?' AND temporada <> 'Todas'
                       GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()
    s = con.execute("""SELECT team_id, season_label, j FROM standings ORDER BY 1, 2""").fetchall()
    assert a == s


@pytest.mark.parametrize("page", ["page_home", "page_team", "page_player", "page_coach",
                                  "page_ask", "page_about"])
def test_public_page_runs(pub, page, monkeypatch):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("FUTPRED_PUBLIC_DB", str(pub))
    at = AppTest.from_string(textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(APP_DIR)!r})
        import public_views
        public_views.{page}()
    """), default_timeout=120)
    at.run()
    assert not at.exception, at.exception


def test_public_views_never_touch_private_base():
    src = (APP_DIR / "public_views.py").read_text(encoding="utf-8")
    for bad in ("silver.", "gold.", "bronze.", "futpred.duckdb\"", "import views"):
        assert bad not in src, f"public_views referencia a base privada: {bad}"
