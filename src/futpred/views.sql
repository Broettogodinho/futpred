-- Bronze legível: respostas cruas do football-data.org abertas em 1 linha por jogo.
-- Mesmos nomes e valores da API (nada traduzido); `raw` guarda o objeto inteiro do jogo.
CREATE OR REPLACE VIEW bronze.fdo_match_raw AS
SELECT
    r.endpoint, r.fetched_at,
    (m->>'id')::BIGINT                     AS id,
    m->>'utcDate'                          AS utc_date,
    m->>'status'                           AS status,
    TRY_CAST(m->>'matchday' AS INTEGER)    AS matchday,
    m->>'stage'                            AS stage,
    m->'season'->>'startDate'              AS season_start,
    (m->'homeTeam'->>'id')::BIGINT         AS home_team_id,
    m->'homeTeam'->>'name'                 AS home_team_name,
    (m->'awayTeam'->>'id')::BIGINT         AS away_team_id,
    m->'awayTeam'->>'name'                 AS away_team_name,
    m->'score'->>'winner'                  AS score_winner,
    TRY_CAST(m->'score'->'fullTime'->>'home' AS INTEGER) AS ft_home,
    TRY_CAST(m->'score'->'fullTime'->>'away' AS INTEGER) AS ft_away,
    TRY_CAST(m->'score'->'halfTime'->>'home' AS INTEGER) AS ht_home,
    TRY_CAST(m->'score'->'halfTime'->>'away' AS INTEGER) AS ht_away,
    m->'referees'                          AS referees,
    m->>'lastUpdated'                      AS last_updated,
    m                                      AS raw
FROM bronze.raw_payload r,
     unnest(from_json(r.payload->'matches', '["json"]')) AS t(m)
WHERE r.source = 'football-data.org' AND r.status_code = 200
  AND r.endpoint LIKE '%/matches?%';

-- Participação por jogo, fonte única: API-Football (scouts completos) + Transfermarkt
-- (só minutos/gols). Um atleta pode ter ids diferentes por fonte até existir player_xref (KAN-25).
CREATE OR REPLACE VIEW silver.player_appearance AS
SELECT s.match_id, s.player_id, s.team_id, m.kickoff_utc::DATE AS match_date, m.competition_key,
       s.is_starter, s.minutes, s.goals, s.assists, s.yellow_cards, s.red_cards,
       split_part(s.player_id, ':', 1) AS source                -- prefixo do id = fonte
FROM silver.player_match_stats s JOIN silver.match m USING (match_id)
UNION ALL
SELECT t.match_id, t.player_id, t.team_id, m.kickoff_utc::DATE, m.competition_key,
       t.is_starter, t.minutes, t.goals, t.assists, t.yellow_cards, t.red_cards, 'transfermarkt'
FROM silver.tm_player_match t JOIN silver.match m USING (match_id);

-- Gold: agregados por temporada (o que o site mostra)

CREATE OR REPLACE VIEW silver.player_season AS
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

CREATE OR REPLACE VIEW silver.player_absences AS
SELECT a.player_id, m.competition_key, m.season_label,
       COUNT(*) FILTER (WHERE a.reason = 'injury')     AS jogos_perdidos_lesao,
       COUNT(*) FILTER (WHERE a.reason = 'suspension') AS jogos_perdidos_suspensao,
       COUNT(*)                                        AS jogos_perdidos_total
FROM silver.match_absence a JOIN silver.match m USING (match_id)
GROUP BY ALL;

-- Linha "time x jogo x período" com estatísticas a favor E contra
CREATE OR REPLACE VIEW silver.team_match_period AS
-- Parte dos JOGOS (todo jogo com placar tem linha 'ALL', mesmo sem estatísticas,
-- ex.: fontes só de resultado); estatísticas entram por LEFT JOIN quando existem.
-- Linhas '1ST'/'2ND' só aparecem para jogos com estatísticas por tempo.
WITH sides AS (
    SELECT m.*, s.is_home, p.period,
           CASE WHEN s.is_home THEN m.home_team_id ELSE m.away_team_id END AS team_id,
           CASE WHEN s.is_home THEN m.away_team_id ELSE m.home_team_id END AS opponent_id
    FROM silver.match m
    CROSS JOIN (VALUES (TRUE), (FALSE)) s(is_home)
    CROSS JOIN (VALUES ('ALL'), ('1ST'), ('2ND')) p(period)
    WHERE m.home_goals IS NOT NULL
)
SELECT
    m.match_id, m.period, m.competition_key, m.season_label, m.kickoff_utc, m.is_knockout,
    m.team_id, m.is_home,
    m.opponent_id,
    CASE WHEN m.is_home THEN m.home_formation  ELSE m.away_formation  END AS formacao,
    CASE WHEN m.is_home THEN m.away_formation  ELSE m.home_formation  END AS formacao_adv,
    CASE WHEN m.is_home THEN m.home_manager_id ELSE m.away_manager_id END AS manager_id,
    CASE WHEN m.is_home THEN m.away_manager_id ELSE m.home_manager_id END AS manager_adv_id,
    CASE WHEN m.is_home THEN m.home_goals ELSE m.away_goals END AS gols_pro,
    CASE WHEN m.is_home THEN m.away_goals ELSE m.home_goals END AS gols_contra,
    CASE WHEN m.is_home THEN m.home_goals_ht ELSE m.away_goals_ht END AS gols_pro_1t,
    CASE WHEN m.is_home THEN m.away_goals_ht ELSE m.home_goals_ht END AS gols_contra_1t,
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
FROM sides m
LEFT JOIN silver.team_match_stats t
       ON t.match_id = m.match_id AND t.team_id = m.team_id AND t.period = m.period
LEFT JOIN silver.team_match_stats o
       ON o.match_id = m.match_id AND o.team_id = m.opponent_id AND o.period = m.period
WHERE m.period = 'ALL' OR t.match_id IS NOT NULL;

-- Jogo inteiro (o que a maioria das análises usa)
CREATE OR REPLACE VIEW silver.team_match AS
SELECT * EXCLUDE (period) FROM silver.team_match_period WHERE period = 'ALL';

CREATE OR REPLACE VIEW silver.team_season AS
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
FROM silver.team_match
GROUP BY ALL;
