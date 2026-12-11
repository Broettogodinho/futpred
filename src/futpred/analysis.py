"""Perguntas respondidas com dados.

Exemplos:
  "Contra times fechados, em jogos de liga, em casa, como o Corinthians se porta?"
      vs_estilo(con, "Corinthians", mando="casa", so_liga=True)
  "Fora de casa, que formas de jogar deram mais certo para o Corinthians no Brasileirão?"
      estilos_que_funcionam(con, "Corinthians", mando="fora", competicao="BRA_A")

Viés de placar: o estilo medido no jogo TODO é afetado pelo resultado — quem
sai na frente tende a ceder posse e recuar. Por isso `estilos_que_funcionam`
usa por padrão o estilo do 1º TEMPO (periodo="1T"), que reflete melhor o plano
de jogo. Ainda é associação, não causa; use `estilo_por_placar` para ver como
o time muda depois de sair na frente ou atrás.
"""
from __future__ import annotations

import pandas as pd

RESUMO = """
    count(*)                                             AS jogos,
    count(*) FILTER (WHERE gols_pro > gols_contra)       AS v,
    count(*) FILTER (WHERE gols_pro = gols_contra)       AS e,
    count(*) FILTER (WHERE gols_pro < gols_contra)       AS d,
    round(avg(pontos), 2)                                AS pontos_por_jogo,
    round(100 * avg(pontos) / 3, 1)                      AS aproveitamento_pct,
    round(avg(gols_pro), 2)                              AS gols_pro,
    round(avg(gols_contra), 2)                           AS gols_contra,
    round(avg(expected_goals), 2)                        AS xg,
    round(avg(xg_conc), 2)                               AS xg_contra,
    round(avg(shots), 1)                                 AS chutes,
    round(avg(big_chances), 2)                           AS chances_claras,
    round(avg(possession_pct), 1)                        AS posse
"""


def team_id(con, nome: str) -> str:
    rows = con.execute("""SELECT t.team_id, t.name, count(m.match_id) n FROM silver.team t
                          LEFT JOIN silver.match m ON t.team_id IN (m.home_team_id, m.away_team_id)
                          WHERE t.name ILIKE ? GROUP BY ALL ORDER BY n DESC""",
                       [f"%{nome}%"]).fetchall()
    if not rows:
        raise ValueError(f"Time '{nome}' não encontrado.")
    return rows[0][0]


PERIODO = {"1T": "1ST", "2T": "2ND", "jogo": "ALL", None: "ALL"}


def _filtros(con, time, mando, competicao, temporadas, so_liga, alias="s", periodo=None):
    where = [f"{alias}.team_id = ?", f"{alias}.period = '{PERIODO[periodo]}'"]
    params = [team_id(con, time)]
    if mando:
        where.append(f"{alias}.is_home = {'TRUE' if mando == 'casa' else 'FALSE'}")
    if competicao:
        where.append(f"{alias}.competition_key = ?"); params.append(competicao)
    if temporadas:
        where.append(f"{alias}.season_label IN ({','.join('?' * len(temporadas))})")
        params += list(temporadas)
    if so_liga:
        where.append(f"NOT {alias}.is_knockout")
    return " AND ".join(where), params


def vs_estilo(con, time, mando=None, competicao=None, temporadas=None, so_liga=True,
              estilo_adversario=None) -> pd.DataFrame:
    """Desempenho do time agrupado pelo perfil (na temporada) do ADVERSÁRIO.

    estilo_adversario: filtra um rótulo, ex. 'Bloco baixo', 'Contra-ataque',
                       'Pressão alta' ou 'fechado' (bloco baixo + pouca posse).
    """
    where, params = _filtros(con, time, mando, competicao, temporadas, so_liga)
    q = f"""
        SELECT CASE WHEN GROUPING(fechado) = 0 THEN 'Fechado?'
                    WHEN GROUPING(defesa_adv) = 0 THEN 'Defesa do adversário'
                    ELSE 'Construção do adversário' END AS dimensao,
               coalesce(CASE WHEN fechado THEN 'Fechado' WHEN NOT fechado THEN 'Não fechado' END,
                        defesa_adv, construcao_adv) AS perfil_adversario,
               {RESUMO}
        FROM (SELECT s.*, o.fechado, o.defesa AS defesa_adv, o.construcao AS construcao_adv
              FROM silver.team_match_style s
              JOIN silver.team_season_style o
                ON o.team_id = s.opponent_id AND o.competition_key = s.competition_key
               AND o.season_label = s.season_label
              WHERE {where}) s
        GROUP BY GROUPING SETS ((fechado), (defesa_adv), (construcao_adv))
        HAVING perfil_adversario IS NOT NULL
        ORDER BY dimensao DESC, pontos_por_jogo DESC"""
    df = con.execute(q, params).df()
    if estilo_adversario:
        e = estilo_adversario.lower()
        e = "fechado" if e == "fechados" else e
        df = df[df.perfil_adversario.str.lower() == e]
    return df


def jogos_vs_estilo(con, time, mando=None, competicao=None, temporadas=None, so_liga=True,
                    fechado=True, periodo="jogo") -> pd.DataFrame:
    """Lista os jogos contra adversários fechados (para conferir caso a caso).
    As colunas de estilo do próprio time são do `periodo` escolhido."""
    where, params = _filtros(con, time, mando, competicao, temporadas, so_liga, periodo=periodo)
    return con.execute(f"""
        SELECT s.kickoff_utc::DATE AS data, s.season_label, ta.name AS adversario,
               s.gols_pro, s.gols_contra, s.formacao, s.construcao, s.defesa, s.largura,
               s.possession_pct AS posse, s.expected_goals AS xg
        FROM silver.team_match_style s
        JOIN silver.team_season_style o
          ON o.team_id = s.opponent_id AND o.competition_key = s.competition_key
         AND o.season_label = s.season_label
        JOIN silver.team ta ON ta.team_id = s.opponent_id
        WHERE {where} AND o.fechado = ?
        ORDER BY data DESC""", params + [fechado]).df()


def estilos_que_funcionam(con, time, mando=None, competicao=None, temporadas=None,
                          so_liga=False, min_jogos=3, periodo="1T") -> pd.DataFrame:
    """Desempenho (resultado final) agrupado pelo PRÓPRIO estilo do time.

    periodo="1T" (padrão): estilo do 1º tempo — menos contaminado pelo placar.
    periodo="jogo": estilo no jogo todo. Jogos sem estatística do período ficam de fora.
    """
    where, params = _filtros(con, time, mando, competicao, temporadas, so_liga, periodo=periodo)
    q = f"""
        SELECT CASE WHEN GROUPING(formacao) = 0 THEN 'Formação'
                    WHEN GROUPING(construcao) = 0 THEN 'Construção'
                    WHEN GROUPING(defesa) = 0 THEN 'Defesa'
                    ELSE 'Largura' END AS dimensao,
               coalesce(formacao, construcao, defesa, largura) AS estilo,
               {RESUMO}
        FROM silver.team_match_style s
        WHERE {where}
        GROUP BY GROUPING SETS ((formacao), (construcao), (defesa), (largura))
        HAVING count(*) >= {int(min_jogos)} AND estilo IS NOT NULL
        ORDER BY dimensao, pontos_por_jogo DESC"""
    return con.execute(q, params).df()


def estilo_por_placar(con, time, mando=None, competicao=None, temporadas=None,
                      so_liga=False) -> pd.DataFrame:
    """Como o time joga no 2º tempo conforme o placar do intervalo (reação ao placar)."""
    where, params = _filtros(con, time, mando, competicao, temporadas, so_liga, periodo="2T")
    return con.execute(f"""
        SELECT placar_intervalo, {RESUMO},
               mode(construcao) AS construcao_tipica_2t, mode(defesa) AS defesa_tipica_2t
        FROM silver.team_match_style s
        WHERE {where} AND placar_intervalo IS NOT NULL
        GROUP BY placar_intervalo ORDER BY placar_intervalo""", params).df()


def perfil_time(con, time, competicao=None) -> pd.DataFrame:
    tid = team_id(con, time)
    q = """SELECT season_label, competition_key, jogos, formacao_mais_usada, construcao, defesa,
                  largura, fechado, round(posse,1) posse, round(ppda,2) ppda,
                  round(pontos_por_jogo,2) ppj
           FROM silver.team_season_style WHERE team_id = ?"""
    params = [tid]
    if competicao:
        q += " AND competition_key = ?"; params.append(competicao)
    return con.execute(q + " ORDER BY season_label", params).df()


def perfil_tecnico(con, nome) -> pd.DataFrame:
    return con.execute("SELECT * FROM silver.coach_profile WHERE tecnico ILIKE ? ORDER BY jogos DESC",
                       [f"%{nome}%"]).df()


def emprestados(con, time=None) -> pd.DataFrame:
    """Atletas emprestados: ao time (chegaram) e pelo time (cedidos)."""
    q = "SELECT * FROM silver.player_loan_status WHERE emprestado"
    params = []
    if time:
        tid = team_id(con, time)
        q += " AND (to_team_id = ? OR from_team_id = ?)"; params = [tid, tid]
    return con.execute(q + " ORDER BY desde DESC", params).df()


def titulos(con, time=None) -> pd.DataFrame:
    q = """SELECT g.competition_key, g.season_label, t.name AS campeao, g.criterio,
                  g.temporada_encerrada
           FROM silver.titles g JOIN silver.team t USING (team_id)"""
    params = []
    if time:
        q += " WHERE g.team_id = ?"; params.append(team_id(con, time))
    return con.execute(q + " ORDER BY season_label DESC, competition_key", params).df()


def cli(con, args):
    pd.set_option("display.width", 200); pd.set_option("display.max_columns", 30)
    t = args.tipo
    if t == "vs-estilo":
        print(vs_estilo(con, args.time, args.mando, args.competicao, args.temporadas,
                        estilo_adversario=args.estilo_adversario).to_string(index=False))
        print("\nJogos contra adversários fechados:")
        print(jogos_vs_estilo(con, args.time, args.mando, args.competicao,
                              args.temporadas, periodo=args.periodo or "jogo").to_string(index=False))
    elif t == "estilos-que-funcionam":
        per = args.periodo or "1T"
        print(f"Estilo medido: {'1º tempo' if per == '1T' else 'jogo todo'} | resultado: final\n")
        print(estilos_que_funcionam(con, args.time, args.mando, args.competicao,
                                    args.temporadas, periodo=per).to_string(index=False))
        print("\nComo o time reage ao placar do intervalo (estilo do 2º tempo):")
        print(estilo_por_placar(con, args.time, args.mando, args.competicao,
                                args.temporadas).to_string(index=False))
        print("\nObs.: associação, não causa (ver analysis.py).")
    elif t == "perfil-time":
        print(perfil_time(con, args.time, args.competicao).to_string(index=False))
    elif t == "perfil-tecnico":
        print(perfil_tecnico(con, args.tecnico).to_string(index=False))
    elif t == "emprestados":
        print(emprestados(con, args.time).to_string(index=False))
    elif t == "titulos":
        print(titulos(con, args.time).to_string(index=False))
