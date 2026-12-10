"""Páginas do site PÚBLICO. Leem só o arquivo do export (data/publico.duckdb).

Nada aqui pode consultar a base completa: o export é a fronteira do que é público.
"""
from __future__ import annotations

import os
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
PUB_PATH = Path(os.environ.get("FUTPRED_PUBLIC_DB", ROOT / "data" / "publico.duckdb"))
import style  # noqa: E402

ACCENT, NEG, MUTED = style.INDIGO, style.RED, style.SLATE
GITHUB_URL = os.environ.get("FUTPRED_GITHUB", "")
POSICAO = {"G": "Goleiro", "D": "Defensor", "M": "Meio-campista", "F": "Atacante"}


@st.cache_resource
def connection():
    return duckdb.connect(str(PUB_PATH), read_only=True)


@st.cache_data(ttl=3600)
def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    return connection().cursor().execute(sql, list(params)).df()


def tag(text, color=ACCENT):
    return (f"<span style='background:{color}1a;color:{color};border:1px solid {color}55;"
            f"padding:2px 10px;border-radius:12px;margin-right:6px;font-size:0.9rem'>{text}</span>")


def footer():
    meta = q("SELECT * FROM meta").iloc[0]
    st.divider()
    st.caption(f"{meta.nota} Atualizado em {pd.Timestamp(meta.gerado_em):%d/%m/%Y}.")


def pick_comp_season(key, allow_all=False):
    comps = q("SELECT competition_key, name FROM competition ORDER BY name")
    names = dict(zip(comps.competition_key, comps.name))
    c1, c2 = st.columns(2)
    comp = c1.selectbox("Competição", list(names), format_func=names.get, key=f"{key}_c")
    seasons = q("SELECT season_label FROM season WHERE competition_key=? ORDER BY 1 DESC",
                (comp,)).season_label.tolist()
    season = c2.selectbox("Temporada", (["Todas"] if allow_all else []) + seasons, key=f"{key}_s")
    return comp, season


def team_names(comp):
    df = q("""SELECT DISTINCT t.team_id, t.name FROM team_profile p JOIN team t USING (team_id)
              WHERE p.competition_key=? ORDER BY 2""", (comp,))
    return dict(zip(df.team_id, df.name))


# ---------------------------------------------------------------- páginas
def page_home():
    st.title("futpred")
    st.markdown("#### Análise de desempenho e estilo de jogo no futebol, com dados")
    st.markdown(
        "Projeto pessoal de análise de dados: um pipeline que coleta, organiza e modela "
        "dados de partidas para responder perguntas como *“contra times fechados, em casa, "
        "como esse time se porta?”* e para prever resultados.")
    k = q("""SELECT (SELECT sum(jogos) FROM season) jogos,
                    (SELECT count(*) FROM team) times,
                    (SELECT count(DISTINCT player_id) FROM player_percentiles) atletas,
                    (SELECT count(*) FROM coach_profile) tecnicos""").iloc[0]
    c = st.columns(4)
    for col, (lbl, v) in zip(c, [("Jogos analisados", k.jogos), ("Times", k.times),
                                 ("Atletas com perfil", k.atletas), ("Técnicos", k.tecnicos)]):
        col.metric(lbl, f"{int(v):,}".replace(",", "."))

    comp, season = pick_comp_season("home")
    left, right = st.columns([5, 3])
    with left:
        st.subheader("Classificação")
        tab = q("""SELECT t.name AS Time, j AS J, pts AS Pts, v AS V, e AS E, d AS D,
                          gp AS GP, gc AS GC, sg AS SG
                   FROM standings s JOIN team t USING (team_id)
                   WHERE competition_key=? AND season_label=?
                   ORDER BY pts DESC, sg DESC, gp DESC""", (comp, season))
        tab.index = range(1, len(tab) + 1)
        st.dataframe(tab, width="stretch", height=min(38 * len(tab) + 40, 780))
    with right:
        st.subheader("Mapa de estilos")
        prof = q("""SELECT t.name, p.pct_posse, p.pct_pressao, p.pontos_por_jogo, p.fechado
                    FROM team_profile p JOIN team t USING (team_id)
                    WHERE competition_key=? AND season_label=?""", (comp, season))
        fig = px.scatter(prof, x="pct_posse", y="pct_pressao", text="name",
                         size=prof.pontos_por_jogo.clip(lower=0.3),
                         color=prof.fechado.map({True: "Fechado", False: "Não fechado"}),
                         color_discrete_map={"Fechado": NEG, "Não fechado": ACCENT},
                         labels={"pct_posse": "Posse (percentil)", "pct_pressao": "Pressão (percentil)",
                                 "color": ""})
        fig.update_traces(textposition="top center", textfont_size=10)
        fig.update_layout(height=460, margin=dict(l=10, r=10, t=10, b=10),
                          xaxis_range=[-25, 125], yaxis_range=[-12, 115],
                          legend=dict(orientation="h", y=-0.15))
        st.plotly_chart(fig, width="stretch")
        st.caption("Tamanho da bolha = pontos por jogo.")
    footer()


def page_team():
    st.title("Time")
    comp, season = pick_comp_season("team")
    names = team_names(comp)
    tid = st.selectbox("Time", list(names), format_func=names.get)
    p = q("SELECT * FROM team_profile WHERE team_id=? AND competition_key=? AND season_label=?",
          (tid, comp, season))
    if p.empty:
        st.info("Sem perfil para essa temporada.")
        return
    p = p.iloc[0]
    st.markdown(tag(p.formacao_mais_usada or "?") + tag(f"Construção: {p.construcao}") +
                tag(f"Defesa: {p.defesa}") + tag(f"Largura: {p.largura}") +
                (tag("Time fechado", NEG) if p.fechado else ""), unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        axes = {"Posse": p.pct_posse, "Volume de passe": p.pct_volume_passe,
                "Bola longa": p.pct_bola_longa, "Pressão": p.pct_pressao,
                "Cruzamentos": p.pct_cruzamentos, "Chutes": p.pct_chutes,
                "Cede poucos chutes": p.pct_defesa_chutes}
        r = [None if pd.isna(v) else v for v in axes.values()]
        fig = go.Figure(go.Scatterpolar(r=r + r[:1], theta=list(axes) + [list(axes)[0]],
                                        fill="toself", line_color=ACCENT))
        fig.update_layout(polar=dict(radialaxis=dict(range=[0, 100], tickvals=[25, 50, 75])),
                          showlegend=False, height=380, margin=dict(l=80, r=80, t=30, b=30))
        st.plotly_chart(fig, width="stretch")
        st.caption("Percentil do time na liga e temporada (100 = maior da liga).")
    with c2:
        curve = q("""SELECT jogo, pontos_acumulados FROM points_curve
                     WHERE team_id=? AND competition_key=? AND season_label=? ORDER BY jogo""",
                  (tid, comp, season))
        fig = px.line(curve, x="jogo", y="pontos_acumulados", markers=True,
                      labels={"jogo": "Jogo", "pontos_acumulados": "Pontos acumulados"})
        fig.update_traces(line_color=ACCENT)
        fig.update_layout(height=380, margin=dict(l=10, r=10, t=30, b=10))
        st.plotly_chart(fig, width="stretch")
    st.subheader("Evolução do estilo")
    hist = q("""SELECT season_label AS Temporada, formacao_mais_usada AS Formação, construcao AS Construção,
                       defesa AS Defesa, largura AS Largura, pontos_por_jogo AS "Pontos/jogo"
                FROM team_profile WHERE team_id=? AND competition_key=? ORDER BY 1 DESC""", (tid, comp))
    st.dataframe(hist, hide_index=True, width="stretch")
    footer()


def page_player():
    st.title("Atleta")
    st.caption("Percentis por 90 minutos comparados com atletas da mesma posição, na mesma "
               "competição e temporada (mínimo de 450 minutos).")
    comp, season = pick_comp_season("player")
    pl = q("""SELECT p.player_id, p.name, t.name AS team, p.posicao
              FROM player_percentiles p LEFT JOIN team t USING (team_id)
              WHERE competition_key=? AND season_label=? ORDER BY p.name""", (comp, season))
    pl["label"] = pl.name + " — " + pl.team.fillna("?") + " (" + pl.posicao.map(lambda x: POSICAO.get(x, x)) + ")"
    if pl.empty:
        st.info("Sem atletas com minutos suficientes nessa temporada.")
        return
    labels = dict(zip(pl.player_id, pl.label))
    pid = st.selectbox("Atleta", list(labels), format_func=labels.get)
    row = q("""SELECT * FROM player_percentiles WHERE player_id=? AND competition_key=? AND season_label=?""",
            (pid, comp, season)).iloc[0]
    meta_cols = {"player_id", "name", "competition_key", "season_label", "posicao", "team_id", "minutos", "jogos"}
    pct = row.drop(labels=list(meta_cols)).astype(float)
    c = st.columns(3)
    c[0].metric("Posição", POSICAO.get(row.posicao, row.posicao))
    c[1].metric("Jogos", int(row.jogos))
    c[2].metric("Minutos", f"{int(row.minutos):,}".replace(",", "."))
    df = pct.rename("percentil").reset_index().rename(columns={"index": "métrica"})
    df["cor"] = df.percentil.map(lambda v: ACCENT if v >= 66 else (MUTED if v >= 33 else NEG))
    fig = go.Figure(go.Bar(x=df.percentil, y=df["métrica"], orientation="h", marker_color=df.cor,
                           text=df.percentil.map(lambda v: f"{v:.0f}"), textposition="outside"))
    fig.update_layout(height=40 * len(df) + 60, xaxis_range=[0, 110],
                      yaxis=dict(autorange="reversed"), margin=dict(l=10, r=10, t=10, b=10))
    st.plotly_chart(fig, width="stretch")
    st.caption("Verde: terço superior da posição · cinza: meio · vermelho: terço inferior. "
               "Em faltas cometidas e erros, percentil alto = comete menos.")
    footer()


def page_coach():
    st.title("Técnico")
    coaches = q("SELECT manager_id, tecnico FROM coach_profile ORDER BY tecnico")
    if coaches.empty:
        st.info("Sem técnicos no export.")
        return
    names = dict(zip(coaches.manager_id, coaches.tecnico))
    mid = st.selectbox("Técnico", list(names), format_func=names.get)
    r = q("SELECT * FROM coach_profile WHERE manager_id=?", (mid,)).iloc[0]
    c = st.columns(3)
    c[0].metric("Jogos", int(r.jogos))
    c[1].metric("Clubes", int(r.clubes))
    c[2].metric("Aproveitamento", f"{r.aproveitamento_pct:.0f}%")
    st.markdown(tag(r.formacao_mais_usada or "?") + tag(f"Construção: {r.construcao_tipica}") +
                tag(f"Defesa: {r.defesa_tipica}") + tag(f"Largura: {r.largura_tipica}"),
                unsafe_allow_html=True)
    st.subheader("Por clube e temporada")
    st.dataframe(q("""SELECT t.name AS Clube, c.season_label AS Temporada, c.jogos AS Jogos,
                             c.aproveitamento_pct AS "Aprov. %", c.formacao AS Formação,
                             c.construcao AS Construção, c.defesa AS Defesa
                      FROM coach_by_club c JOIN team t USING (team_id)
                      WHERE manager_id=? ORDER BY 2 DESC""", (mid,)),
                 hide_index=True, width="stretch")
    footer()


def _bars(df, ycol, title=None):
    df = df.sort_values("aproveitamento_pct")
    fig = px.bar(df, x="aproveitamento_pct", y=ycol, orientation="h", text="jogos",
                 labels={"aproveitamento_pct": "Aproveitamento %", ycol: ""},
                 color_discrete_sequence=[ACCENT])
    fig.update_traces(texttemplate="%{text} jogos", textposition="outside")
    fig.update_layout(height=60 * len(df) + 80, xaxis_range=[0, 115], title=title,
                      margin=dict(l=10, r=10, t=40 if title else 10, b=10))
    return fig


def page_ask():
    st.title("Pergunte aos dados")
    comp, season = pick_comp_season("ask", allow_all=True)
    names = team_names(comp)
    c1, c2 = st.columns([2, 1])
    tid = c1.selectbox("Time", list(names), format_func=names.get, key="ask_t")
    mando = {"Casa": "casa", "Fora": "fora", "Todos": "todos"}[
        c2.radio("Mando", ["Casa", "Fora", "Todos"], horizontal=True)]
    args = (tid, comp, season, mando)
    t1, t2, t3 = st.tabs(["Contra cada estilo de adversário", "Que forma de jogar deu mais certo",
                          "Reação ao placar"])
    with t1:
        st.caption("Jogos de liga, agrupados pelo perfil do adversário na temporada.")
        df = q("""SELECT * FROM answer_vs_style
                  WHERE team_id=? AND competition_key=? AND temporada=? AND mando=?""", args)
        if df.empty:
            st.info("Sem jogos para esse filtro.")
        for dim in ["Fechado?", "Defesa do adversário", "Construção do adversário"]:
            d = df[df.dimensao == dim]
            if not d.empty:
                st.plotly_chart(_bars(d, "perfil_adversario", dim), width="stretch")
    with t2:
        per = st.radio("Estilo medido no", ["1º tempo (recomendado)", "jogo todo"], horizontal=True)
        min_j = st.slider("Mínimo de jogos por estilo", 1, 10, 3)
        df = q("""SELECT * FROM answer_own_style
                  WHERE team_id=? AND competition_key=? AND temporada=? AND mando=? AND periodo=?
                    AND jogos >= ?""", args + ("1T" if per.startswith("1") else "jogo", min_j))
        if df.empty:
            st.info("Sem jogos suficientes para esse filtro.")
        for dim in ["Construção", "Defesa", "Largura", "Formação"]:
            d = df[df.dimensao == dim]
            if not d.empty:
                st.plotly_chart(_bars(d, "estilo", dim), width="stretch")
        st.caption("Associação, não causa: o resultado também depende da força do adversário.")
    with t3:
        df = q("""SELECT placar_intervalo AS "No intervalo", jogos AS Jogos, aproveitamento_pct AS "Aprov. %",
                         construcao_tipica_2t AS "Construção no 2º tempo",
                         defesa_tipica_2t AS "Defesa no 2º tempo"
                  FROM answer_score_state
                  WHERE team_id=? AND competition_key=? AND temporada=? AND mando=?""", args)
        st.dataframe(df, hide_index=True, width="stretch")
    footer()


def page_about():
    st.title("Sobre o projeto")
    st.markdown(f"""
**O que é.** Um projeto pessoal de análise de dados de futebol: coleta, modelagem e
análise de partidas para descrever o estilo de jogo de times e técnicos e prever resultados.

**Arquitetura**
- **Coleta**: extrator em Python, configurável por arquivo (competições, temporadas, fontes).
- **Armazenamento**: DuckDB em camadas *bronze* (resposta crua), *silver* (modelo normalizado)
  e *gold* (agregações e métricas).
- **Perfil tático**: cada time é classificado por jogo e por temporada em formação,
  construção, defesa e largura, por percentil dentro da própria liga. O estilo é medido
  no 1º tempo para reduzir o viés do placar.
- **Modelo**: Elo e forma recente com regressão multinomial, avaliado por temporada
  (log loss e Brier) e comparado com as odds de fechamento do mercado.
- **Publicação**: este site lê apenas um arquivo exportado com análises derivadas.

**Governança de dados.** Os dados brutos (estatísticas jogo a jogo e por atleta) ficam
numa base privada e não são publicados. O que aparece aqui são métricas, percentis,
classificações e respostas produzidas a partir deles.
{f"**Código**: [{GITHUB_URL}]({GITHUB_URL})" if GITHUB_URL else ""}
""")
    footer()
