-- Gold: agregados por temporada (o que o site mostra)

CREATE OR REPLACE VIEW gold.player_season AS
SELECT
    p.player_id, p.name, m.competition_key, m.season_label, s.team_id,
    COUNT(*)                                        AS jogos,
    COUNT(*) FILTER (WHERE s.is_starter)            AS jogos_titular,
    COUNT(*) FILTER (WHERE NOT s.is_starter)        AS jogos_reserva,
    SUM(s.minutes)                                  AS minutos,
    SUM(s.goals)                                    AS gols,
    SUM(s.assists)                                  AS passes_para_gol,
    SUM(s.key_passes)                               AS passes_chave,
    SUM(s.passes_accurate)                          AS passes_certos,
    SUM(s.passes_total - s.passes_accurate)         AS passes_errados,
    SUM(s.shots_on_target)                          AS chutes_certos,
    SUM(s.shots_off_target + s.shots_blocked)       AS chutes_errados,
    SUM(s.dribbles_won)                             AS dribles,
    SUM(s.tackles)                                  AS desarmes,
    SUM(s.ball_recoveries)                          AS recuperacoes,
    SUM(s.interceptions)                            AS interceptacoes,
    SUM(s.fouls_committed)                          AS faltas_cometidas,
    SUM(s.fouls_suffered)                           AS faltas_sofridas,
    SUM(s.yellow_cards)                             AS cartoes_amarelos,
    SUM(s.red_cards)                                AS cartoes_vermelhos,
    SUM(s.errors_lead_to_shot + s.errors_lead_to_goal) AS erros_defensivos,
    AVG(s.rating)                                   AS nota_media
FROM silver.player_match_stats s
JOIN silver.match  m USING (match_id)
JOIN silver.player p USING (player_id)
WHERE s.minutes > 0
GROUP BY ALL;

CREATE OR REPLACE VIEW gold.player_absences AS
SELECT a.player_id, m.competition_key, m.season_label,
       COUNT(*) FILTER (WHERE a.reason = 'injury')     AS jogos_perdidos_lesao,
       COUNT(*) FILTER (WHERE a.reason = 'suspension') AS jogos_perdidos_suspensao,
       COUNT(*)                                        AS jogos_perdidos_total
FROM silver.match_absence a JOIN silver.match m USING (match_id)
GROUP BY ALL;

-- Linha "time x jogo x período" com estatísticas a favor E contra
CREATE OR REPLACE VIEW gold.team_match_period AS
SELECT
    m.match_id, t.period, m.competition_key, m.season_label, m.kickoff_utc, m.is_knockout,
    t.team_id, t.is_home,
    o.team_id AS opponent_id,
    CASE WHEN t.is_home THEN m.home_formation  ELSE m.away_formation  END AS formacao,
    CASE WHEN t.is_home THEN m.away_formation  ELSE m.home_formation  END AS formacao_adv,
    CASE WHEN t.is_home THEN m.home_manager_id ELSE m.away_manager_id END AS manager_id,
    CASE WHEN t.is_home THEN m.away_manager_id ELSE m.home_manager_id END AS manager_adv_id,
    CASE WHEN t.is_home THEN m.home_goals ELSE m.away_goals END AS gols_pro,
    CASE WHEN t.is_home THEN m.away_goals ELSE m.home_goals END AS gols_contra,
    CASE WHEN t.is_home THEN m.home_goals_ht ELSE m.away_goals_ht END AS gols_pro_1t,
    CASE WHEN t.is_home THEN m.away_goals_ht ELSE m.home_goals_ht END AS gols_contra_1t,
    t.possession_pct, t.shots, t.shots_on_target, t.big_chances, t.corners,
    t.fouls, t.offsides, t.passes, t.passes_accurate, t.long_balls, t.crosses,
    t.tackles, t.interceptions, t.expected_goals,
    t.penalties_scored + t.penalties_missed AS penaltis_a_favor,
    o.shots            AS shots_conc,
    o.shots_on_target  AS shots_on_target_conc,
    o.big_chances      AS big_chances_conc,
    o.corners          AS corners_conc,
    o.fouls            AS fouls_suffered,
    o.offsides         AS offsides_opp,
    o.passes           AS passes_opp,
    o.expected_goals   AS xg_conc,
    o.penalties_scored + o.penalties_missed AS penaltis_contra
FROM silver.match m
JOIN silver.team_match_stats t ON t.match_id = m.match_id
JOIN silver.team_match_stats o ON o.match_id = m.match_id AND o.team_id <> t.team_id
                              AND o.period = t.period;

-- Jogo inteiro (o que a maioria das análises usa)
CREATE OR REPLACE VIEW gold.team_match AS
SELECT * EXCLUDE (period) FROM gold.team_match_period WHERE period = 'ALL';

CREATE OR REPLACE VIEW gold.team_season AS
SELECT
    team_id, competition_key, season_label,
    COUNT(*)                                   AS jogos,
    COUNT(*) FILTER (WHERE NOT is_knockout)    AS jogos_liga,
    COUNT(*) FILTER (WHERE is_knockout)        AS jogos_mata_mata,
    COUNT(*) FILTER (WHERE is_home)            AS jogos_casa,
    COUNT(*) FILTER (WHERE NOT is_home)        AS jogos_fora,
    SUM(gols_pro)                              AS gols_marcados,
    SUM(gols_contra)                           AS gols_sofridos,
    SUM(gols_pro) FILTER (WHERE is_home)       AS gols_casa,
    SUM(gols_pro) FILTER (WHERE NOT is_home)   AS gols_fora,
    SUM(fouls)                                 AS faltas_cometidas,
    SUM(fouls_suffered)                        AS faltas_sofridas,
    SUM(shots)                                 AS chutes,
    SUM(shots_on_target)                       AS chutes_a_gol,
    SUM(big_chances)                           AS chances_claras,
    SUM(shots_conc)                            AS chutes_concedidos,
    SUM(shots_on_target_conc)                  AS chutes_a_gol_concedidos,
    SUM(big_chances_conc)                      AS chances_claras_concedidas,
    SUM(offsides)                              AS impedimentos_cometidos,
    SUM(offsides_opp)                          AS impedimentos_provocados,
    SUM(corners)                               AS escanteios_a_favor,
    SUM(corners_conc)                          AS escanteios_contra,
    SUM(penaltis_a_favor)                      AS penaltis_a_favor,
    SUM(penaltis_contra)                       AS penaltis_contra,
    -- Estilo de jogo (derivado)
    AVG(possession_pct)                                        AS posse_media,
    SUM(long_balls)::DOUBLE / NULLIF(SUM(passes), 0)           AS pct_bola_longa,
    SUM(crosses)::DOUBLE / NULLIF(COUNT(*), 0)                 AS cruzamentos_por_jogo,
    SUM(passes_opp)::DOUBLE / NULLIF(SUM(tackles + interceptions + fouls), 0)
                                                               AS ppda_aprox
FROM gold.team_match
GROUP BY ALL;
