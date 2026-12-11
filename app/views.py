"""Páginas do site futpred (importadas por streamlit_app.py).

Site futpred (uso pessoal).

    streamlit run app/streamlit_app.py                         # base real: data/futpred.duckdb
    FUTPRED_DB=data/demo.duckdb streamlit run app/streamlit_app.py   # base demo

Abre o DuckDB só para leitura. Feche a coleta (pipeline) antes de abrir o site:
o DuckDB não deixa um processo ler enquanto outro está escrevendo.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from futpred import analysis  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import style  # noqa: E402

DB_PATH = Path(os.environ.get("FUTPRED_DB", ROOT / "data" / "futpred.duckdb"))
ACCENT, NEG, NEU = style.INDIGO, style.RED, style.SLATE

# ------------------------------------------------------------------ dados
@st.cache_resource
def connection():
    return duckdb.connect(str(DB_PATH), read_only=True)


def cur():
    return connection().cursor()  # cursor por chamada: conexão DuckDB não é thread-safe


@st.cache_data(ttl=600)
def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    return cur().execute(sql, list(params)).df()


def seasons(comp=None):
    sql = "SELECT DISTINCT season_label FROM silver.match"
    df = q(sql + (" WHERE competition_key = ?" if comp else "") + " ORDER BY 1 DESC",
           (comp,) if comp else ())
    return df.season_label.tolist()


def competitions():
    return q("""SELECT DISTINCT m.competition_key, coalesce(c.name, m.competition_key) AS name
                FROM silver.match m LEFT JOIN silver.competition c USING (competition_key)
                ORDER BY 2""")


def pick_competition(key="comp"):
    comps = competitions()
    if comps.empty:
        return None
    labels = dict(zip(comps.competition_key, comps.name))
    return st.selectbox("Competição", list(labels), format_func=labels.get, key=key)


def n0(x) -> int:
    """Inteiro tolerante a NULL/NaN (`NaN or 0` não funciona: NaN é verdadeiro)."""
    return 0 if x is None or pd.isna(x) else int(x)


def fmt_pct(x):
    return "—" if pd.isna(x) else f"{x:.0f}%"


tag = style.tag


# ------------------------------------------------------------------ páginas
def page_overview():
    style.hero("Visão geral", "Classificação, campeões e o tamanho da base")
    if "demo" in DB_PATH.name:
        st.info("Você está vendo a **base demo** (dados fictícios).")
    k = q("""SELECT (SELECT count(*) FROM silver.match) jogos,
                    (SELECT count(DISTINCT team_id) FROM silver.team) times,
                    (SELECT count(*) FROM silver.player) atletas,
                    (SELECT count(*) FROM silver.manager) tecnicos""").iloc[0]
    c = st.columns(4)
    labels = {"jogos": "Jogos", "times": "Times", "atletas": "Atletas", "tecnicos": "Técnicos"}
    for col, (key, v) in zip(c, k.items()):
        col.metric(labels[key], f"{v:,}".replace(",", "."))

    comp = pick_competition()
    if not comp:
        return
    season = st.selectbox("Temporada", seasons(comp))
    left, right = st.columns([5, 3])
    with left:
        st.subheader("Classificação")
        tab = q("""SELECT t.name AS Time, count(*) J, sum(pontos) Pts,
                          count(*) FILTER (WHERE gols_pro > gols_contra) V,
                          count(*) FILTER (WHERE gols_pro = gols_contra) E,
                          count(*) FILTER (WHERE gols_pro < gols_contra) D,
                          sum(gols_pro) GP, sum(gols_contra) GC, sum(gols_pro - gols_contra) SG
                   FROM silver.team_match_metrics m JOIN silver.team t USING (team_id)
                   WHERE period='ALL' AND competition_key=? AND season_label=? AND NOT is_knockout
                   GROUP BY ALL ORDER BY Pts DESC, SG DESC, GP DESC""", (comp, season))
        res = q("""SELECT t.name AS Time, kickoff_utc,
                          CASE WHEN gols_pro > gols_contra THEN 'V'
                               WHEN gols_pro = gols_contra THEN 'E' ELSE 'D' END AS r
                   FROM silver.team_match_metrics m JOIN silver.team t USING (team_id)
                   WHERE period='ALL' AND competition_key=? AND season_label=? AND NOT is_knockout
                   ORDER BY kickoff_utc""", (comp, season))
        form = {k: g.r.tolist()[-5:] for k, g in res.groupby("Time")}
        st.markdown(style.standings(tab, form), unsafe_allow_html=True)
    with right:
        st.subheader("Completude dos dados")
        st.dataframe(q("""SELECT season_label AS Temporada, count(*) AS Jogos,
                                 round(avg(has_team_stats::INT)*100) AS "% estat. time",
                                 round(avg(has_player_stats::INT)*100) AS "% estat. atleta"
                          FROM silver.match WHERE competition_key=? GROUP BY 1 ORDER BY 1 DESC""",
                       (comp,)), width="stretch", hide_index=True)
        st.subheader("Campeões")
        st.dataframe(q("""SELECT g.season_label AS Temporada, t.name AS Campeão,
                                 CASE WHEN g.temporada_encerrada THEN '' ELSE 'em andamento' END AS Obs
                          FROM silver.titles g JOIN silver.team t USING (team_id)
                          WHERE competition_key=? ORDER BY 1 DESC""", (comp,)),
                     width="stretch", hide_index=True)


def radar(row: pd.Series, league: pd.DataFrame):
    """Percentil do time na liga em cada eixo (PPDA invertido: maior = pressiona mais)."""
    axes = {"Posse": ("posse", 1), "Volume de passe": ("passes", 1),
            "Bola longa": ("pct_bola_longa", 1), "Pressão": ("ppda", -1),
            "Cruzamentos": ("cruzamentos", 1), "Chutes": ("chutes", 1)}
    vals = []
    for label, (col, sign) in axes.items():
        s = league[col].dropna() * sign
        v = row[col] * sign if pd.notna(row[col]) else None
        vals.append(None if v is None or s.empty else round(100 * (s < v).mean() + 50 * (s == v).mean(), 0))
    fig = go.Figure(go.Scatterpolar(r=vals + vals[:1], theta=list(axes) + [list(axes)[0]],
                                    fill="toself", line_color=ACCENT, name="Percentil na liga"))
    fig.update_layout(polar=dict(radialaxis=dict(range=[0, 100], tickvals=[25, 50, 75])),
                      showlegend=False, height=360, margin=dict(l=80, r=80, t=30, b=30))
    return fig


def page_team():
    style.hero("Time", "Desempenho, perfil tático e elenco na temporada")
    comp = pick_competition("team_comp")
    if not comp:
        return
    c1, c2 = st.columns(2)
    season = c1.selectbox("Temporada", seasons(comp), key="team_season")
    teams = q("""SELECT DISTINCT t.team_id, t.name FROM silver.team_season s JOIN silver.team t USING (team_id)
                 WHERE competition_key=? AND season_label=? ORDER BY 2""", (comp, season))
    names = dict(zip(teams.team_id, teams.name))
    tid = c2.selectbox("Time", list(names), format_func=names.get)

    ts = q("SELECT * FROM silver.team_season WHERE team_id=? AND competition_key=? AND season_label=?",
           (tid, comp, season))
    sty = q("""SELECT * FROM silver.team_season_style WHERE competition_key=? AND season_label=?""",
            (comp, season))
    if ts.empty:
        st.warning("Sem dados para essa combinação.")
        return
    r = ts.iloc[0]
    me = sty[sty.team_id == tid].iloc[0]

    has_stats = pd.notna(r.chutes)  # fontes só de resultado não trazem estatísticas
    m = st.columns(6 if has_stats else 4)
    m[0].metric("Jogos", int(r.jogos))
    m[1].metric("Aproveitamento", fmt_pct(100 * me.pontos_por_jogo / 3))
    m[2].metric("Gols marcados", n0(r.gols_marcados),
                f"{n0(r.gols_casa)} casa / {n0(r.gols_fora)} fora",
                delta_color="off", delta_arrow="off")
    m[3].metric("Gols sofridos", n0(r.gols_sofridos))
    if has_stats:
        m[4].metric("Chances claras", f"{n0(r.chances_claras)} / {n0(r.chances_claras_concedidas)}",
                    "a favor / contra", delta_color="off", delta_arrow="off")
        m[5].metric("Escanteios", f"{n0(r.escanteios_a_favor)} / {n0(r.escanteios_contra)}",
                    "a favor / contra", delta_color="off", delta_arrow="off")

    left, right = st.columns([2, 3])
    with left:
        st.subheader("Perfil tático")
        if not has_stats:
            st.info("O perfil tático precisa de estatísticas por jogo (posse, passes, desarmes), "
                    "que a fonte desta temporada não traz.")
        else:
            st.markdown(tag(me.formacao_mais_usada or "?") + tag(f"Construção: {me.construcao}") +
                        "<br><br>" + tag(f"Defesa: {me.defesa}") + tag(f"Largura: {me.largura}") +
                        (tag("Time fechado", NEG) if me.fechado else ""), unsafe_allow_html=True)
            st.plotly_chart(radar(me, sty), width="stretch")
    with right:
        st.subheader("Pontos acumulados")
        pts = q("""SELECT kickoff_utc::DATE AS data, pontos, is_home FROM silver.team_match_metrics
                   WHERE period='ALL' AND team_id=? AND competition_key=? AND season_label=?
                   ORDER BY kickoff_utc""", (tid, comp, season))
        pts["acumulado"] = pts.pontos.cumsum()
        pts["jogo"] = range(1, len(pts) + 1)
        fig = px.line(pts, x="jogo", y="acumulado", markers=True,
                      labels={"jogo": "Jogo", "acumulado": "Pontos"})
        fig.update_traces(line_color=ACCENT)
        fig.update_layout(height=300, margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, width="stretch")
        if has_stats:
            detail = pd.DataFrame({
                "": ["Chutes", "Chutes a gol", "Faltas", "Impedimentos", "Pênaltis"],
                "A favor": [r.chutes, r.chutes_a_gol, r.faltas_sofridas, r.impedimentos_provocados,
                            r.penaltis_a_favor],
                "Contra / cometidos": [r.chutes_concedidos, r.chutes_a_gol_concedidos, r.faltas_cometidas,
                                       r.impedimentos_cometidos, r.penaltis_contra]})
            st.dataframe(detail, hide_index=True, width="stretch")

    st.subheader("Elenco na temporada")
    squad = q("""SELECT ps.player_id, ps.name AS Atleta, p.position_main AS Pos, ps.jogos AS J,
                        ps.jogos_titular AS Tit, ps.minutos AS Min, ps.gols AS Gols,
                        ps.passes_para_gol AS Assist, ps.passes_chave AS "P. chave",
                        round(ps.nota_media, 2) AS Nota,
                        CASE WHEN l.emprestado AND l.to_team_id = ps.team_id THEN 'emprestado por ' || l.clube_dono END AS Situação
                 FROM silver.player_season ps JOIN silver.player p USING (player_id)
                 LEFT JOIN silver.player_loan_status l USING (player_id)
                 WHERE ps.team_id=? AND ps.competition_key=? AND ps.season_label=?
                 ORDER BY Min DESC""", (tid, comp, season))
    if squad.empty:
        st.info("Sem estatísticas de atletas para esta temporada ainda.")
    else:
        st.dataframe(squad.drop(columns="player_id"), hide_index=True, width="stretch")

    lent = q("""SELECT name AS Atleta, clube_atual AS "Emprestado para", desde AS Desde
                FROM silver.player_loan_status WHERE emprestado AND from_team_id = ?""", (tid,))
    if not lent.empty:
        st.subheader("Cedidos por empréstimo")
        st.dataframe(lent, hide_index=True, width="stretch")


def page_player():
    style.hero("Atleta", "Números por temporada e comparação com a liga")
    players = q("""SELECT p.player_id, p.name || coalesce(' — ' || t.name, '') AS label
                   FROM silver.player p
                   LEFT JOIN (SELECT player_id, arg_max(team_id, snapshot_date) team_id
                              FROM silver.player_snapshot GROUP BY 1) s USING (player_id)
                   LEFT JOIN silver.team t USING (team_id)
                   WHERE EXISTS (SELECT 1 FROM silver.player_match_stats x WHERE x.player_id = p.player_id)
                   ORDER BY p.name""")
    labels = dict(zip(players.player_id, players.label))
    pid = st.selectbox("Buscar atleta", list(labels), format_func=labels.get)
    if not pid:
        return
    p = q("SELECT * FROM silver.player WHERE player_id=?", (pid,)).iloc[0]
    snap = q("""SELECT s.*, t.name AS clube FROM silver.player_snapshot s
                LEFT JOIN silver.team t USING (team_id) WHERE player_id=?
                ORDER BY snapshot_date DESC LIMIT 1""", (pid,))
    loan = q("SELECT * FROM silver.player_loan_status WHERE player_id=?", (pid,))

    st.header(p["name"])
    c = st.columns(6)
    age = (pd.Timestamp.today() - pd.Timestamp(p.birth_date)).days // 365 if pd.notna(p.birth_date) else None
    c[0].metric("Idade", age or "—")
    c[1].metric("Altura", f"{p.height_cm} cm" if pd.notna(p.height_cm) else "—")
    c[2].metric("Peso", f"{p.weight_kg} kg" if pd.notna(p.weight_kg) else "—")
    c[3].metric("Posição", f"{p.position_main or '—'} / {p.position_secondary or '—'}")
    if not snap.empty:
        s = snap.iloc[0]
        c[4].metric("Valor de mercado", f"€ {s.market_value_eur/1e6:.1f} mi" if pd.notna(s.market_value_eur) else "—")
        c[5].metric("Contrato até", pd.Timestamp(s.contract_until).strftime("%m/%Y")
                    if pd.notna(s.contract_until) else "—")
        line = f"**Clube:** {s.clube or '—'}"
        if not loan.empty and loan.iloc[0].emprestado:
            line += f" · {tag('Emprestado por ' + loan.iloc[0].clube_dono, NEG)}"
        st.markdown(line, unsafe_allow_html=True)

    st.subheader("Por temporada")
    ps = q("""SELECT ps.season_label AS Temporada, ps.competition_key AS Comp, t.name AS Time,
                     jogos J, jogos_titular Tit, jogos_reserva Res, minutos Min, gols Gols,
                     passes_para_gol Assist, passes_chave "P. chave",
                     passes_certos "Passes certos", passes_errados "Passes errados",
                     chutes_certos "Chutes no alvo", chutes_errados "Chutes fora/bloq.",
                     dribles Dribles, desarmes Desarmes, recuperacoes Recup, interceptacoes Intercep,
                     faltas_cometidas "Faltas com.", faltas_sofridas "Faltas sof.",
                     cartoes_amarelos CA, cartoes_vermelhos CV, erros_defensivos "Erros def.",
                     round(nota_media, 2) Nota
              FROM silver.player_season ps JOIN silver.team t USING (team_id)
              WHERE player_id=? ORDER BY 1 DESC""", (pid,))
    st.dataframe(ps, hide_index=True, width="stretch")

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Jogos perdidos")
        st.dataframe(q("""SELECT season_label Temporada, jogos_perdidos_lesao "Lesão",
                                 jogos_perdidos_suspensao "Suspensão"
                          FROM silver.player_absences WHERE player_id=? ORDER BY 1 DESC""", (pid,)),
                     hide_index=True, width="stretch")
    with c2:
        st.subheader("Transferências")
        st.dataframe(q("""SELECT strftime(transfer_date, '%d/%m/%Y') Data, from_team_name De,
                                 to_team_name Para,
                                 CASE transfer_type WHEN 'loan' THEN 'Empréstimo'
                                      WHEN 'loan_return' THEN 'Fim de empréstimo'
                                      WHEN 'transfer' THEN 'Transferência'
                                      WHEN 'free' THEN 'Livre' ELSE 'Outro' END Tipo
                          FROM silver.player_transfer
                          WHERE player_id=? ORDER BY 1 DESC""", (pid,)),
                     hide_index=True, width="stretch")


def page_coach():
    style.hero("Técnico", "Como os times dele jogam e rendem")
    coaches = q("SELECT manager_id, tecnico, jogos FROM silver.coach_profile ORDER BY tecnico")
    if coaches.empty:
        st.warning("Nenhum técnico na base ainda (rode `pipeline managers`).")
        return
    labels = dict(zip(coaches.manager_id, coaches.tecnico))
    mid = st.selectbox("Técnico", list(labels), format_func=labels.get)
    r = q("SELECT * FROM silver.coach_profile WHERE manager_id=?", (mid,)).iloc[0]
    c = st.columns(5)
    c[0].metric("Jogos", int(r.jogos))
    c[1].metric("Clubes", int(r.clubes))
    c[2].metric("Aproveitamento", fmt_pct(100 * r.pontos_por_jogo / 3))
    c[3].metric("Gols pró / jogo", r.gols_pro_por_jogo)
    c[4].metric("Gols contra / jogo", r.gols_contra_por_jogo)
    st.markdown(tag(r.formacao_mais_usada or "?") + tag(f"Construção: {r.construcao_tipica}") +
                tag(f"Defesa: {r.defesa_tipica}") + tag(f"Largura: {r.largura_tipica}"),
                unsafe_allow_html=True)
    st.subheader("Por clube e temporada")
    st.dataframe(q("""SELECT t.name Clube, s.season_label Temporada, count(*) Jogos,
                             round(100*avg(pontos)/3) "Aprov. %", mode(formacao) Formação,
                             mode(construcao) Construção, mode(defesa) Defesa,
                             round(avg(possession_pct),1) Posse
                      FROM silver.team_match_style s JOIN silver.team t USING (team_id)
                      WHERE manager_id=? AND period='ALL' GROUP BY ALL ORDER BY 2 DESC""", (mid,)),
                 hide_index=True, width="stretch")


def page_ask():
    style.hero("Pergunte aos dados", "Contra quem e jogando como o time rende melhor")
    comp = pick_competition("ask_comp")
    if not comp:
        return
    teams = q("""SELECT DISTINCT t.name FROM silver.team_season s JOIN silver.team t USING (team_id)
                 WHERE competition_key=? ORDER BY 1""", (comp,)).name.tolist()
    c = st.columns([2, 1, 2])
    team = c[0].selectbox("Time", teams)
    mando_lbl = c[1].radio("Mando", ["Casa", "Fora", "Todos"], horizontal=True)
    mando = {"Casa": "casa", "Fora": "fora", "Todos": None}[mando_lbl]
    temps = c[2].multiselect("Temporadas", seasons(comp), placeholder="Todas")
    if not team:
        st.info("Nenhum time com jogos nessa competição ainda.")
        return
    con = cur()

    tab1, tab2 = st.tabs(["Como se porta contra cada estilo de adversário?",
                          "Que forma de jogar deu mais certo?"])
    with tab1:
        so_liga = st.toggle("Só jogos de liga", value=True)
        df = analysis.vs_estilo(con, team, mando, comp, temps or None, so_liga)
        if df.empty:
            st.info("Sem jogos para esse filtro.")
        else:
            for dim in df.dimensao.unique():
                d = df[df.dimensao == dim]
                fig = px.bar(d, x="perfil_adversario", y="aproveitamento_pct", text="jogos",
                             labels={"perfil_adversario": dim, "aproveitamento_pct": "Aproveitamento %"},
                             color_discrete_sequence=[ACCENT])
                fig.update_traces(texttemplate="%{text} jogos", textposition="outside")
                fig.update_layout(height=280, yaxis_range=[0, 100], margin=dict(l=10, r=10, t=30, b=10),
                                  title=dim)
                st.plotly_chart(fig, width="stretch")
            with st.expander("Tabela completa"):
                st.dataframe(df, hide_index=True, width="stretch")
            st.markdown("**Jogos contra adversários fechados**")
            st.dataframe(analysis.jogos_vs_estilo(con, team, mando, comp, temps or None, so_liga),
                         hide_index=True, width="stretch")
    with tab2:
        per = st.radio("Estilo medido no", ["1º tempo (recomendado)", "jogo todo"], horizontal=True)
        periodo = "1T" if per.startswith("1") else "jogo"
        min_j = st.slider("Mínimo de jogos por estilo", 1, 10, 3)
        df = analysis.estilos_que_funcionam(con, team, mando, comp, temps or None, min_jogos=min_j,
                                            periodo=periodo)
        if df.empty:
            st.info("Sem jogos suficientes (ou sem estatística do 1º tempo) para esse filtro.")
        else:
            fig = px.bar(df, x="aproveitamento_pct", y="estilo", facet_row="dimensao", orientation="h",
                         text="jogos", labels={"aproveitamento_pct": "Aproveitamento %", "estilo": ""},
                         color_discrete_sequence=[ACCENT])
            fig.update_traces(texttemplate="%{text} j", textposition="outside")
            fig.update_yaxes(matches=None, categoryorder="total ascending")  # melhor no topo
            fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
            fig.update_layout(height=140 * df.dimensao.nunique() + 120, xaxis_range=[0, 110],
                              margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(fig, width="stretch")
            st.dataframe(df, hide_index=True, width="stretch")
        st.markdown("**Como o time reage ao placar do intervalo** (estilo do 2º tempo)")
        st.dataframe(analysis.estilo_por_placar(con, team, mando, comp, temps or None),
                     hide_index=True, width="stretch")
        st.caption("Associação, não causa: o resultado também depende da qualidade do adversário.")


