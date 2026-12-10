"""Site público do futpred (portfólio). Lê só o export de análises.

    python -m futpred.export                    # gera data/publico.duckdb
    streamlit run app/public_app.py

    # com a base demo:
    python -m futpred.demo && python -m futpred.export --src data/demo.duckdb --out data/publico_demo.duckdb
    FUTPRED_PUBLIC_DB=data/publico_demo.duckdb streamlit run app/public_app.py
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
import public_views as v  # noqa: E402
import style  # noqa: E402

st.set_page_config(page_title="futpred — análise de futebol", page_icon="⚽", layout="wide")

if not v.PUB_PATH.exists():
    st.title("futpred")
    st.error(f"Export público não encontrado em `{v.PUB_PATH}`. Rode `python -m futpred.export`.")
    st.stop()

pg = st.navigation([
    st.Page(v.page_home, title="Início", icon="🏟️", default=True),
    st.Page(v.page_team, title="Time", icon="🛡️", url_path="time"),
    st.Page(v.page_player, title="Atleta", icon="👟", url_path="atleta"),
    st.Page(v.page_coach, title="Técnico", icon="📋", url_path="tecnico"),
    st.Page(v.page_ask, title="Pergunte aos dados", icon="❓", url_path="perguntas"),
    st.Page(v.page_about, title="Sobre o projeto", icon="ℹ️", url_path="sobre"),
])
style.setup()
pg.run()
