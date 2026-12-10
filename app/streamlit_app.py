"""Site futpred (uso pessoal).

    streamlit run app/streamlit_app.py                               # base real: data/futpred.duckdb
    FUTPRED_DB=data/demo.duckdb streamlit run app/streamlit_app.py   # base demo

Abre o DuckDB só para leitura. Feche a coleta (pipeline) antes de abrir o site:
o DuckDB não deixa um processo ler enquanto outro está escrevendo.
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
import style  # noqa: E402
import views as v  # noqa: E402

st.set_page_config(page_title="futpred", page_icon="⚽", layout="wide")

if not v.DB_PATH.exists():
    st.title("futpred")
    st.error(f"Banco não encontrado em `{v.DB_PATH}`.")
    st.markdown("Para ver o site com dados de exemplo:\n\n"
                "```bash\npython -m futpred.demo\n"
                "FUTPRED_DB=data/demo.duckdb streamlit run app/streamlit_app.py\n```")
    st.stop()

pg = st.navigation([
    st.Page(v.page_overview, title="Visão geral", icon="🏟️", default=True),
    st.Page(v.page_team, title="Time", icon="🛡️", url_path="time"),
    st.Page(v.page_player, title="Atleta", icon="👟", url_path="atleta"),
    st.Page(v.page_coach, title="Técnico", icon="📋", url_path="tecnico"),
    st.Page(v.page_ask, title="Pergunte aos dados", icon="❓", url_path="perguntas"),
])
st.sidebar.caption(f"Base: `{v.DB_PATH.name}`")
style.setup()
pg.run()
