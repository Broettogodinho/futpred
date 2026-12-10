"""Smoke test do site: cada página roda sem erro sobre a base demo."""
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from futpred import demo  # noqa: E402

APP_DIR = Path(__file__).parents[1] / "app"
PAGES = ["page_overview", "page_team", "page_player", "page_coach", "page_ask"]


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    p = tmp_path_factory.mktemp("db") / "demo.duckdb"
    demo.build(p)
    return p


@pytest.mark.parametrize("page", PAGES)
def test_page_runs(demo_db, page, monkeypatch):
    monkeypatch.setenv("FUTPRED_DB", str(demo_db))
    at = AppTest.from_string(textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(APP_DIR)!r})
        import views
        views.{page}()
    """), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    assert sum("fp-hero" in m.value for m in at.markdown) == 1  # cabeçalho da página (style.hero)
    if page == "page_ask":
        assert len(at.dataframe) >= 3  # as duas perguntas renderizam resultado
