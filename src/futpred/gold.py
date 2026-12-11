"""Camada GOLD: tabelas finais, prontas para o site e para BI.

    python -m futpred.gold            # reconstrói as tabelas gold a partir do silver

Regras:
- O silver é conformado: um jogo real = uma linha em silver.match, qualquer que seja a fonte.
  `check_silver` barra a construção se isso não valer.
- Views intermediárias (team_match_period, team_match_style, ...) ficam no silver.
- Aqui só entram tabelas materializadas e completas. O export público (futpred.export)
  apenas copia uma lista de tabelas gold, sem nenhuma lógica.
- Saídas dos modelos (team_strength, scoreline_params, backtest_predictions,
  scoreline_predictions) são gravadas no gold pelos próprios modelos.
"""
from __future__ import annotations

import argparse

import duckdb

from . import db

MIN_MINUTES = 450  # mínimo de minutos na temporada para entrar nos percentis

RESUMO = """
    count(*)                                        AS jogos,
    count(*) FILTER (WHERE gols_pro > gols_contra)  AS v,
    count(*) FILTER (WHERE gols_pro = gols_contra)  AS e,
    count(*) FILTER (WHERE gols_pro < gols_contra)  AS d,
    round(avg(pontos), 2)                           AS pontos_por_jogo,
    round(100 * avg(pontos) / 3, 1)                 AS aproveitamento_pct,
    round(avg(gols_pro), 2)                         AS gols_pro_por_jogo,
    round(avg(gols_contra), 2)                      AS gols_contra_por_jogo,
    round(avg(expected_goals), 2)                   AS xg_por_jogo,
    round(avg(possession_pct), 1)                   AS posse_media
"""

# filtros de mando e temporada "explodidos" para o site só filtrar linhas prontas
MANDO = """CROSS JOIN (VALUES ('casa'), ('fora'), ('todos')) AS md(mando)"""
MANDO_OK = """(md.mando = 'todos' OR (md.mando = 'casa') = s.is_home)"""
TEMPORADA = """CROSS JOIN LATERAL (SELECT unnest([s.season_label, 'Todas']) AS temporada) tp"""

# percentis de atleta: (rótulo, expressão por 90, maior é melhor?)
PLAYER_METRICS = [
    ("Gols", "goals", True),
    ("Assistências", "assists", True),
    ("Passes-chave", "key_passes", True),
    ("Passes certos", "passes_accurate", True),
    ("Chutes no alvo", "shots_on_target", True),
    ("Dribles certos", "dribbles_won", True),
    ("Desarmes", "tackles", True),
    ("Interceptações", "interceptions", True),
    ("Recuperações", "ball_recoveries", True),
    ("Faltas sofridas", "fouls_suffered", True),
    ("Faltas cometidas", "fouls_committed", False),
    ("Erros defensivos", "errors_lead_to_shot + errors_lead_to_goal", False),
]


def definitions(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """nome da tabela gold -> SQL que a produz a partir do silver."""
    t = {}
    t["competition"] = """
        SELECT DISTINCT c.competition_key, c.name, c.country, c.format
        FROM silver.competition c JOIN silver.match m USING (competition_key)"""
    t["season"] = """
        SELECT competition_key, season_label, count(*) AS jogos,
               round(avg(has_team_stats::INT) * 100) AS pct_jogos_com_estatistica
        FROM silver.match GROUP BY ALL"""
    t["team"] = """
        SELECT DISTINCT t.team_id, t.name, t.country FROM silver.team t
        JOIN silver.match m ON t.team_id IN (m.home_team_id, m.away_team_id)"""
    t["standings"] = """
        SELECT competition_key, season_label, team_id,
               count(*) AS j, sum(pontos) AS pts,
               count(*) FILTER (WHERE gols_pro > gols_contra) AS v,
               count(*) FILTER (WHERE gols_pro = gols_contra) AS e,
               count(*) FILTER (WHERE gols_pro < gols_contra) AS d,
               sum(gols_pro) AS gp, sum(gols_contra) AS gc, sum(gols_pro - gols_contra) AS sg
        FROM silver.team_match_metrics
        WHERE period = 'ALL' AND NOT is_knockout
        GROUP BY ALL"""
    t["titles"] = "SELECT * FROM silver.titles"
    t["points_curve"] = """
        SELECT competition_key, season_label, team_id,
               row_number() OVER w AS jogo, sum(pontos) OVER w AS pontos_acumulados
        FROM silver.team_match_metrics WHERE period = 'ALL'
        WINDOW w AS (PARTITION BY competition_key, season_label, team_id ORDER BY kickoff_utc)"""
    # perfil tático: rótulos + percentis na liga (sem as médias brutas)
    t["team_profile"] = """
        SELECT team_id, competition_key, season_label, jogos,
               formacao_mais_usada, construcao, defesa, largura, fechado,
               round(pontos_por_jogo, 2) AS pontos_por_jogo,
               round(100 * pr_longa)  AS pct_bola_longa,
               round(100 * pr_passes) AS pct_volume_passe,
               round(100 * (1 - pr_ppda)) AS pct_pressao,
               round(100 * pr_cruz)   AS pct_cruzamentos,
               round(100 * percent_rank() OVER (PARTITION BY competition_key, season_label ORDER BY posse))  AS pct_posse,
               round(100 * percent_rank() OVER (PARTITION BY competition_key, season_label ORDER BY chutes)) AS pct_chutes,
               round(100 * percent_rank() OVER (PARTITION BY competition_key, season_label ORDER BY chutes_concedidos DESC)) AS pct_defesa_chutes
        FROM silver.team_season_style
        WHERE posse IS NOT NULL  -- temporada sem estatística: sem perfil (não 0/100 inventado)"""
    t["coach_profile"] = """
        SELECT manager_id, tecnico, jogos, clubes, formacao_mais_usada, construcao_tipica,
               defesa_tipica, largura_tipica, pontos_por_jogo,
               round(100 * pontos_por_jogo / 3, 1) AS aproveitamento_pct
        FROM silver.coach_profile"""
    t["coach_by_club"] = f"""
        SELECT s.manager_id, s.team_id, s.competition_key, s.season_label,
               mode(s.formacao) AS formacao, mode(s.construcao) AS construcao,
               mode(s.defesa) AS defesa, {RESUMO}
        FROM silver.team_match_style s
        WHERE s.manager_id IS NOT NULL AND s.period = 'ALL'
        GROUP BY ALL"""
    # pergunta 1: desempenho por perfil (de temporada) do ADVERSÁRIO — só jogos de liga
    t["answer_vs_style"] = f"""
        SELECT s.team_id, s.competition_key, tp.temporada, md.mando,
               d.dimensao, d.perfil_adversario, {RESUMO}
        FROM silver.team_match_style s
        JOIN silver.team_season_style o
          ON o.team_id = s.opponent_id AND o.competition_key = s.competition_key
         AND o.season_label = s.season_label
        {MANDO} {TEMPORADA}
        CROSS JOIN LATERAL (SELECT unnest([
              {{'dimensao': 'Fechado?', 'perfil_adversario':
                    CASE WHEN o.fechado THEN 'Fechado' ELSE 'Não fechado' END}},
              {{'dimensao': 'Defesa do adversário', 'perfil_adversario': o.defesa}},
              {{'dimensao': 'Construção do adversário', 'perfil_adversario': o.construcao}}
            ], recursive := true)) d
        WHERE s.period = 'ALL' AND NOT s.is_knockout AND {MANDO_OK}
          AND o.posse IS NOT NULL AND d.perfil_adversario IS NOT NULL
        GROUP BY ALL"""
    # pergunta 2: desempenho pelo PRÓPRIO estilo (1º tempo ou jogo todo)
    t["answer_own_style"] = f"""
        SELECT s.team_id, s.competition_key, tp.temporada, md.mando,
               CASE s.period WHEN '1ST' THEN '1T' ELSE 'jogo' END AS periodo,
               d.dimensao, d.estilo, {RESUMO}
        FROM silver.team_match_style s
        {MANDO} {TEMPORADA}
        CROSS JOIN LATERAL (SELECT unnest([
              {{'dimensao': 'Formação', 'estilo': s.formacao}},
              {{'dimensao': 'Construção', 'estilo': s.construcao}},
              {{'dimensao': 'Defesa', 'estilo': s.defesa}},
              {{'dimensao': 'Largura', 'estilo': s.largura}}
            ], recursive := true)) d
        WHERE s.period IN ('1ST', 'ALL') AND {MANDO_OK} AND d.estilo IS NOT NULL
        GROUP BY ALL"""
    # pergunta 3: reação ao placar do intervalo (estilo do 2º tempo)
    t["answer_score_state"] = f"""
        SELECT s.team_id, s.competition_key, tp.temporada, md.mando, s.placar_intervalo,
               {RESUMO}, mode(s.construcao) AS construcao_tipica_2t, mode(s.defesa) AS defesa_tipica_2t
        FROM silver.team_match_style s
        {MANDO} {TEMPORADA}
        WHERE s.period = '2ND' AND s.placar_intervalo IS NOT NULL AND {MANDO_OK}
        GROUP BY ALL"""
    # percentis de atleta por 90 min, dentro de competição + temporada + posição
    per90 = ",\n".join(
        f"sum({expr})::DOUBLE / NULLIF(sum(minutes), 0) * 90 AS m{i}"
        for i, (_, expr, _) in enumerate(PLAYER_METRICS))
    # "menor é melhor": 1 - percent_rank em ordem crescente, para que empates no
    # melhor valor (ex.: zero erros) fiquem todos em 100, e não no meio da escala
    win = "OVER (PARTITION BY competition_key, season_label, posicao ORDER BY m{i})"
    pct = ",\n".join(
        (f"round(100 * percent_rank() {win.format(i=i)})" if better
         else f"round(100 * (1 - percent_rank() {win.format(i=i)}))") + f' AS "{label}"'
        for i, (label, _, better) in enumerate(PLAYER_METRICS))
    t["player_percentiles"] = f"""
        WITH base AS (
            SELECT s.player_id, p.name, m.competition_key, m.season_label,
                   coalesce(p.position_main, mode(s.position_played)) AS posicao,
                   arg_max(s.team_id, s.minutes) AS team_id,
                   sum(s.minutes) AS minutos, count(*) FILTER (WHERE s.minutes > 0) AS jogos,
                   {per90}
            FROM silver.player_match_stats s
            JOIN silver.match m USING (match_id) JOIN silver.player p USING (player_id)
            GROUP BY s.player_id, p.name, p.position_main, m.competition_key, m.season_label
            HAVING sum(s.minutes) >= {MIN_MINUTES}
        )
        SELECT player_id, name, competition_key, season_label, posicao, team_id, minutos, jogos,
               {pct}
        FROM base"""
    # comportamento por tempo de jogo (só resultados: placar do intervalo e final)
    t["team_halves"] = """
        WITH s AS (
            SELECT m.competition_key, m.season_label, t.team_id, t.is_home,
                   t.gp, t.gc, t.gp1, t.gc1,
                   CASE WHEN t.gp > t.gc THEN 3 WHEN t.gp = t.gc THEN 1 ELSE 0 END AS pts,
                   CASE WHEN t.gp1 > t.gc1 THEN 'Vencendo' WHEN t.gp1 < t.gc1 THEN 'Perdendo'
                        ELSE 'Empatando' END AS intervalo
            FROM silver.match m
            CROSS JOIN LATERAL (SELECT unnest([
                {'team_id': m.home_team_id, 'is_home': true,  'gp': m.home_goals, 'gc': m.away_goals,
                 'gp1': m.home_goals_ht, 'gc1': m.away_goals_ht},
                {'team_id': m.away_team_id, 'is_home': false, 'gp': m.away_goals, 'gc': m.home_goals,
                 'gp1': m.away_goals_ht, 'gc1': m.home_goals_ht}], recursive := true)) t
            WHERE m.status = 'finished' AND m.home_goals_ht IS NOT NULL AND NOT coalesce(m.is_knockout, false)
        )
        SELECT competition_key, tp.temporada, team_id, md.mando,
               count(*) AS jogos,
               round(avg(gp1), 2) AS gols_pro_1t, round(avg(gp - gp1), 2) AS gols_pro_2t,
               round(avg(gc1), 2) AS gols_contra_1t, round(avg(gc - gc1), 2) AS gols_contra_2t,
               count(*) FILTER (WHERE intervalo = 'Vencendo') AS vencendo_intervalo,
               round(100 * avg((pts = 3)::INT) FILTER (WHERE intervalo = 'Vencendo'), 1) AS pct_segurou_vitoria,
               count(*) FILTER (WHERE intervalo = 'Perdendo') AS perdendo_intervalo,
               round(100 * avg((pts >= 1)::INT) FILTER (WHERE intervalo = 'Perdendo'), 1) AS pct_reagiu,
               count(*) FILTER (WHERE intervalo = 'Perdendo' AND pts = 3) AS viradas,
               count(*) FILTER (WHERE intervalo = 'Empatando') AS empatando_intervalo,
               round(avg(pts) FILTER (WHERE intervalo = 'Empatando'), 2) AS pts_apos_empate_intervalo
        FROM s
        CROSS JOIN (VALUES ('casa'), ('fora'), ('todos')) AS md(mando)
        CROSS JOIN LATERAL (SELECT unnest([s.season_label, 'Todas']) AS temporada) tp
        WHERE md.mando = 'todos' OR (md.mando = 'casa') = s.is_home
        GROUP BY ALL"""
    # confronto direto: resumo derivado (contagens), não a lista de jogos
    t["head_to_head"] = """
        SELECT competition_key, least(home_team_id, away_team_id) AS time_a,
               greatest(home_team_id, away_team_id) AS time_b, count(*) AS jogos,
               count(*) FILTER (WHERE (home_goals > away_goals AND home_team_id < away_team_id)
                                   OR (away_goals > home_goals AND away_team_id < home_team_id)) AS vitorias_a,
               count(*) FILTER (WHERE home_goals = away_goals) AS empates,
               count(*) FILTER (WHERE (home_goals > away_goals AND home_team_id > away_team_id)
                                   OR (away_goals > home_goals AND away_team_id > home_team_id)) AS vitorias_b,
               min(season_label) AS desde
        FROM silver.match WHERE status = 'finished' AND home_goals IS NOT NULL
        GROUP BY ALL"""
    has_backtest = con.execute("""SELECT count(*) FROM information_schema.tables
                                  WHERE table_schema='gold' AND table_name='backtest_predictions'""").fetchone()[0]
    if has_backtest:
        t["model_predictions"] = """
            SELECT p.match_id, m.competition_key, m.season_label, m.kickoff_utc::DATE AS data,
                   m.home_team_id, m.away_team_id, p.p_home, p.p_draw, p.p_away,
                   CASE WHEN m.home_goals > m.away_goals THEN 'H'
                        WHEN m.home_goals = m.away_goals THEN 'D' ELSE 'A' END AS resultado
            FROM gold.backtest_predictions p JOIN silver.match m USING (match_id)"""
    return t


def check_silver(con: duckdb.DuckDBPyConnection) -> None:
    """Silver conformado: no máximo um jogo por competição, temporada, mandante, visitante e data."""
    dup = con.execute("""
        SELECT competition_key, season_label, home_team_id, away_team_id,
               kickoff_utc::DATE AS data, count(*) AS n, list(match_id) AS ids
        FROM silver.match GROUP BY ALL HAVING count(*) > 1 LIMIT 5""").fetchall()
    if dup:
        raise ValueError(f"silver.match tem jogos duplicados (fontes não conciliadas): {dup}")


def build(con: duckdb.DuckDBPyConnection, verbose: bool = False) -> dict[str, int]:
    """(Re)cria todas as tabelas gold. Idempotente."""
    check_silver(con)
    counts = {}
    for name, sql in definitions(con).items():
        con.execute(f"CREATE OR REPLACE TABLE gold.{name} AS {sql}")
        counts[name] = con.execute(f"SELECT count(*) FROM gold.{name}").fetchone()[0]
        if verbose:
            print(f"  gold.{name:<22} {counts[name]:>8} linhas")
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(db.DEFAULT_DB))
    args = ap.parse_args()
    con = db.connect(args.db)
    build(con, verbose=True)
    con.close()
    print("Gold reconstruído.")


if __name__ == "__main__":
    main()
