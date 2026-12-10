"""Identidade visual do futpred (site privado e público).

Linguagem de site de fantasy — cabeçalho escuro, números grandes em cards, classificação
com zonas e forma recente — com paleta própria: azul-marinho, índigo e âmbar.
Regra da casa: nada de verde (nem em vitória/G4: positivo = índigo).
"""
from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

NAVY = "#0f172a"      # cabeçalho, barra lateral
NAVY_2 = "#1e293b"
INDIGO = "#4338ca"    # cor principal / positivo
INDIGO_L = "#e0e7ff"
AMBER = "#f59e0b"     # destaque (pontos, números)
RED = "#dc2626"       # negativo
SLATE = "#94a3b8"     # neutro
INK = "#0f172a"
BG = "#f8fafc"

# sem verde em nenhuma série de gráfico
COLORWAY = [INDIGO, AMBER, RED, "#0ea5e9", "#a855f7", "#64748b", "#f97316", "#1e3a8a"]

_CSS = f"""
<style>
.block-container {{ padding-top: 1.6rem; }}
h1, h2, h3 {{ letter-spacing: -0.02em; color: {INK}; }}
code {{ color: {INDIGO}; background: {INDIGO_L}; }}  /* o padrão do Streamlit é verde */
[data-testid="stSidebar"] code {{ color: {AMBER}; background: {NAVY_2}; }}
h2, h3 {{ font-weight: 800; }}

/* cards de número (st.metric) */
[data-testid="stMetric"] {{
  background: #fff; border: 1px solid #e2e8f0; border-radius: 14px;
  padding: 14px 16px 12px; box-shadow: 0 1px 2px rgba(15,23,42,.06);
  border-top: 4px solid {INDIGO};
}}
[data-testid="stMetricLabel"] p {{ text-transform: uppercase; font-size: .72rem;
  letter-spacing: .06em; color: #64748b; font-weight: 700; }}
[data-testid="stMetricValue"] {{ font-weight: 800; color: {INK}; }}

/* abas */
.stTabs [data-baseweb="tab-list"] {{ gap: 6px; }}
.stTabs [data-baseweb="tab"] {{ background: #eef2ff; border-radius: 999px; padding: 6px 14px; }}
.stTabs [aria-selected="true"] {{ background: {INDIGO}; color: #fff; }}
.stTabs [aria-selected="true"] p {{ color: #fff; }}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {{ display: none; }}

/* cabeçalho de página */
.fp-hero {{ background: linear-gradient(120deg, {NAVY} 0%, {NAVY_2} 60%, #312e81 100%);
  color: #fff; border-radius: 18px; padding: 22px 26px; margin-bottom: 18px;
  position: relative; overflow: hidden; }}
.fp-hero:after {{ content: ""; position: absolute; right: -40px; top: -40px; width: 180px;
  height: 180px; border-radius: 50%; border: 18px solid rgba(245,158,11,.18); }}
.fp-hero .kicker {{ color: {AMBER}; font-weight: 800; font-size: .75rem;
  letter-spacing: .14em; text-transform: uppercase; }}
.fp-hero h1 {{ color: #fff; margin: 2px 0 4px; font-size: 2rem; padding: 0; }}
.fp-hero p {{ color: #cbd5e1; margin: 0; }}

/* classificação */
.fp-table {{ width: 100%; border-collapse: separate; border-spacing: 0 4px; font-size: .92rem; }}
.fp-table th {{ text-align: center; color: #64748b; font-size: .72rem; text-transform: uppercase;
  letter-spacing: .06em; padding: 4px 6px; }}
.fp-table th.l, .fp-table td.l {{ text-align: left; }}
.fp-table td {{ background: #fff; padding: 8px 6px; text-align: center;
  border-top: 1px solid #eef2f7; border-bottom: 1px solid #eef2f7; }}
.fp-table td:first-child {{ border-left: 1px solid #eef2f7; border-radius: 10px 0 0 10px; }}
.fp-table td:last-child {{ border-right: 1px solid #eef2f7; border-radius: 0 10px 10px 0; }}
.fp-table td.team {{ font-weight: 700; color: {INK}; }}
.fp-table td.pts {{ font-weight: 800; color: {INK}; font-size: 1rem; }}
.fp-pos {{ display: inline-block; min-width: 26px; padding: 2px 0; border-radius: 8px;
  font-weight: 800; font-size: .8rem; background: #f1f5f9; color: #475569; }}
.fp-pos.top {{ background: {INDIGO}; color: #fff; }}
.fp-pos.mid {{ background: {INDIGO_L}; color: {INDIGO}; }}
.fp-pos.low {{ background: {RED}; color: #fff; }}
.fp-form {{ display: inline-flex; gap: 3px; }}
.fp-form span {{ width: 18px; height: 18px; border-radius: 50%; font-size: .62rem; font-weight: 800;
  color: #fff; display: inline-flex; align-items: center; justify-content: center; }}
.fp-form .V {{ background: {INDIGO}; }} .fp-form .E {{ background: {SLATE}; }}
.fp-form .D {{ background: {RED}; }}
.fp-legend {{ font-size: .78rem; color: #64748b; margin-top: 6px; }}
.fp-legend b {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px;
  margin: 0 4px 0 10px; vertical-align: middle; }}

/* tags */
.fp-tag {{ display: inline-block; padding: 3px 12px; border-radius: 999px; margin: 0 6px 6px 0;
  font-size: .85rem; font-weight: 600; }}
</style>
"""


def setup() -> None:
    """Chamar uma vez por página: CSS + tema dos gráficos."""
    st.markdown(_CSS, unsafe_allow_html=True)
    tpl = go.layout.Template(pio.templates["plotly_white"])
    tpl.layout.colorway = COLORWAY
    tpl.layout.font = dict(family="Inter, Segoe UI, sans-serif", color=INK)
    pio.templates["futpred"] = tpl
    pio.templates.default = "futpred"


def hero(title: str, subtitle: str = "", kicker: str = "futpred") -> None:
    st.markdown(f"<div class='fp-hero'><div class='kicker'>{html.escape(kicker)}</div>"
                f"<h1>{html.escape(title)}</h1><p>{html.escape(subtitle)}</p></div>",
                unsafe_allow_html=True)


def tag(text: str, color: str = INDIGO) -> str:
    return (f"<span class='fp-tag' style='background:{color}1a;color:{color};"
            f"border:1px solid {color}55'>{html.escape(str(text))}</span>")


def form_bubbles(results: list[str]) -> str:
    return "<span class='fp-form'>" + "".join(
        f"<span class='{r}'>{r}</span>" for r in results) + "</span>"


def standings(tab: pd.DataFrame, form: dict[str, list[str]] | None = None,
              top: int = 4, mid: int = 6, low: int = 4) -> str:
    """Tabela de classificação em HTML.

    tab: colunas Time, J, Pts, V, E, D, GP, GC, SG (já ordenada).
    Zonas: 1..top (forte), top+1..mid (clara), últimas `low` (vermelho) — só com 16+ times.
    """
    n = len(tab)
    zones = n >= 16
    cols = ["J", "V", "E", "D", "GP", "GC", "SG"]
    head = ("<tr><th>#</th><th class='l'>Time</th><th>Pts</th>"
            + "".join(f"<th>{c}</th>" for c in cols)
            + ("<th>Últimos 5</th>" if form else "") + "</tr>")
    rows = []
    for i, r in enumerate(tab.itertuples(index=False), start=1):
        cls = ""
        if zones:
            cls = "top" if i <= top else "mid" if i <= mid else "low" if i > n - low else ""
        cells = "".join(f"<td>{int(getattr(r, c)):+d}</td>" if c == "SG"
                        else f"<td>{int(getattr(r, c))}</td>" for c in cols)
        f = f"<td>{form_bubbles(form.get(r.Time, []))}</td>" if form else ""
        rows.append(f"<tr><td><span class='fp-pos {cls}'>{i}</span></td>"
                    f"<td class='team l'>{html.escape(str(r.Time))}</td>"
                    f"<td class='pts'>{int(r.Pts)}</td>{cells}{f}</tr>")
    legend = (f"<div class='fp-legend'><b style='background:{INDIGO}'></b>1º–{top}º"
              f"<b style='background:{INDIGO_L}'></b>{top + 1}º–{mid}º"
              f"<b style='background:{RED}'></b>últimos {low}</div>") if zones else ""
    return f"<table class='fp-table'>{head}{''.join(rows)}</table>{legend}"
