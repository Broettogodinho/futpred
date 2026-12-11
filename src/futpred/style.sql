-- =====================================================================
-- Perfil tático no formato "tática de EA FC", derivado das estatísticas.
-- Cada dimensão é classificada pelo PERCENTIL dentro da mesma
-- competição + temporada (um "bloco baixo" no Brasileirão é comparado
-- com o Brasileirão, não com a Premier League).
--
--   Construção : Passe curto | Equilibrado | Bola longa | Contra-ataque
--   Defesa     : Agressivo | Alto | Equilibrado | Bloco baixo
--   Largura    : Por dentro | Misto | Pelos lados
--   + formação usada no jogo
--
-- Proxies (sem dados de coordenadas):
--   PPDA ~ passes do adversário / (desarmes + interceptações + faltas)
--          baixo = pressiona muito; alto = espera atrás
-- =====================================================================

CREATE OR REPLACE VIEW silver.team_match_metrics AS
SELECT
    tm.*,
    CASE WHEN gols_pro > gols_contra THEN 3 WHEN gols_pro = gols_contra THEN 1 ELSE 0 END AS pontos,
    passes_opp::DOUBLE / NULLIF(tackles + interceptions + fouls, 0) AS ppda,
    long_balls::DOUBLE / NULLIF(passes, 0)                        AS pct_bola_longa,
    -- placar no intervalo: separa "como começou" de "como reagiu ao placar"
    CASE WHEN gols_pro_1t > gols_contra_1t THEN 'Vencendo'
         WHEN gols_pro_1t < gols_contra_1t THEN 'Perdendo'
         WHEN gols_pro_1t IS NOT NULL THEN 'Empatando' END        AS placar_intervalo
FROM silver.team_match_period tm;

-- macro para os rótulos (usada no nível jogo e no nível temporada)
CREATE OR REPLACE MACRO rotulo_construcao(posse, pr_longa, pr_passes) AS
    CASE WHEN posse IS NULL THEN NULL
         WHEN posse <= 42 AND pr_longa >= 0.5            THEN 'Contra-ataque'
         WHEN pr_longa >= 0.67                           THEN 'Bola longa'
         WHEN posse >= 55 AND pr_passes >= 0.6           THEN 'Passe curto'
         ELSE 'Equilibrado' END;

CREATE OR REPLACE MACRO rotulo_defesa(pr_ppda) AS
    CASE WHEN pr_ppda IS NULL THEN NULL
         WHEN pr_ppda <= 0.20 THEN 'Agressivo'
         WHEN pr_ppda <= 0.45 THEN 'Alto'
         WHEN pr_ppda >= 0.75 THEN 'Bloco baixo'
         ELSE 'Equilibrado' END;

CREATE OR REPLACE MACRO rotulo_largura(pr_cruz) AS
    CASE WHEN pr_cruz IS NULL THEN NULL
         WHEN pr_cruz >= 0.67 THEN 'Pelos lados'
         WHEN pr_cruz <= 0.33 THEN 'Por dentro'
         ELSE 'Misto' END;

-- Estilo DENTRO de cada jogo
CREATE OR REPLACE VIEW silver.team_match_style AS
WITH pr AS (
    SELECT *,
        percent_rank() OVER w_longa  AS pr_longa,
        percent_rank() OVER w_passes AS pr_passes,
        percent_rank() OVER w_ppda   AS pr_ppda,
        percent_rank() OVER w_cruz   AS pr_cruz
    FROM silver.team_match_metrics
    WINDOW w_longa  AS (PARTITION BY competition_key, season_label, period ORDER BY pct_bola_longa),
           w_passes AS (PARTITION BY competition_key, season_label, period ORDER BY passes),
           w_ppda   AS (PARTITION BY competition_key, season_label, period ORDER BY ppda),
           w_cruz   AS (PARTITION BY competition_key, season_label, period ORDER BY crosses)
)
SELECT *,
    rotulo_construcao(possession_pct, pr_longa, pr_passes)          AS construcao,
    rotulo_defesa(CASE WHEN ppda IS NOT NULL THEN pr_ppda END)       AS defesa,
    rotulo_largura(CASE WHEN crosses IS NOT NULL THEN pr_cruz END)   AS largura
FROM pr;

-- Estilo do time NA TEMPORADA (identidade; usado para classificar adversários)
CREATE OR REPLACE VIEW silver.team_season_style AS
WITH agg AS (
    SELECT team_id, competition_key, season_label,
           count(*) AS jogos,
           avg(possession_pct) AS posse, avg(passes) AS passes,
           avg(pct_bola_longa) AS pct_bola_longa, avg(ppda) AS ppda,
           avg(crosses) AS cruzamentos, avg(shots_conc) AS chutes_concedidos,
           avg(shots) AS chutes, avg(pontos) AS pontos_por_jogo,
           mode(formacao) AS formacao_mais_usada
    FROM silver.team_match_metrics WHERE period = 'ALL' GROUP BY ALL
), pr AS (
    SELECT *,
        percent_rank() OVER (PARTITION BY competition_key, season_label ORDER BY pct_bola_longa) AS pr_longa,
        percent_rank() OVER (PARTITION BY competition_key, season_label ORDER BY passes)         AS pr_passes,
        percent_rank() OVER (PARTITION BY competition_key, season_label ORDER BY ppda)           AS pr_ppda,
        percent_rank() OVER (PARTITION BY competition_key, season_label ORDER BY cruzamentos)    AS pr_cruz
    FROM agg
)
SELECT *,
    rotulo_construcao(posse, pr_longa, pr_passes)                    AS construcao,
    rotulo_defesa(CASE WHEN ppda IS NOT NULL THEN pr_ppda END)        AS defesa,
    rotulo_largura(CASE WHEN cruzamentos IS NOT NULL THEN pr_cruz END) AS largura,
    -- "time fechado": espera atrás e cede pouca posse
    (rotulo_defesa(CASE WHEN ppda IS NOT NULL THEN pr_ppda END) = 'Bloco baixo'
        AND posse < 47) AS fechado
FROM pr;

-- Perfil do técnico = como jogaram os times que ele comandou (todos os clubes)
CREATE OR REPLACE VIEW silver.coach_profile AS
SELECT
    s.manager_id, mg.name AS tecnico, mg.preferred_formation AS formacao_preferida_sofascore,
    count(*)                         AS jogos,
    count(DISTINCT s.team_id)        AS clubes,
    mode(s.formacao)                 AS formacao_mais_usada,
    mode(s.construcao)               AS construcao_tipica,
    mode(s.defesa)                   AS defesa_tipica,
    mode(s.largura)                  AS largura_tipica,
    round(avg(s.possession_pct), 1)  AS posse_media,
    round(avg(s.ppda), 2)            AS ppda_medio,
    round(avg(s.pontos), 2)          AS pontos_por_jogo,
    round(avg(s.gols_pro), 2)        AS gols_pro_por_jogo,
    round(avg(s.gols_contra), 2)     AS gols_contra_por_jogo
FROM silver.team_match_style s
LEFT JOIN silver.manager mg USING (manager_id)
WHERE s.manager_id IS NOT NULL AND s.period = 'ALL'
GROUP BY ALL;

-- Empréstimos: última movimentação de cada atleta
CREATE OR REPLACE VIEW silver.player_loan_status AS
WITH last AS (
    SELECT *, row_number() OVER (PARTITION BY player_id ORDER BY transfer_date DESC) AS rn
    FROM silver.player_transfer
)
SELECT l.player_id, p.name, l.transfer_type = 'loan' AS emprestado,
       l.from_team_name AS clube_dono, l.to_team_name AS clube_atual,
       l.from_team_id, l.to_team_id, l.transfer_date AS desde,
       (SELECT max(ps.contract_until) FROM silver.player_snapshot ps
         WHERE ps.player_id = l.player_id) AS contrato_ate
FROM last l LEFT JOIN silver.player p USING (player_id)
WHERE rn = 1;

-- Conquistas derivadas dos jogos
--   format = 'league'           -> 1º colocado em pontos
--   demais (league_playoff, state, cup, continental) -> vencedor da(s) partida(s) "Final"
CREATE OR REPLACE VIEW silver.titles AS
WITH league AS (           -- pontos corridos: 1º colocado
    SELECT t.competition_key, t.season_label, t.team_id,
           sum(t.pontos) AS pts, sum(t.gols_pro - t.gols_contra) AS saldo, sum(t.gols_pro) AS gp
    FROM silver.team_match_metrics t
    JOIN silver.competition c USING (competition_key)
    WHERE c.format = 'league' AND NOT t.is_knockout AND t.period = 'ALL'
    GROUP BY ALL
), league_rank AS (
    SELECT *, row_number() OVER (PARTITION BY competition_key, season_label
                                 ORDER BY pts DESC, saldo DESC, gp DESC) AS pos
    FROM league
), finals AS (             -- mata-mata: vence quem leva a(s) partida(s) "Final"
    SELECT m.competition_key, m.season_label, t.team_id,
           sum(t.gols_pro - t.gols_contra) AS saldo_final,
           max_by(CASE WHEN (m.winner_code = 1 AND t.is_home) OR (m.winner_code = 2 AND NOT t.is_home)
                       THEN 1 ELSE 0 END, m.kickoff_utc) AS venceu_ultimo_jogo
    FROM silver.match m JOIN silver.team_match t USING (match_id)
    JOIN silver.competition c ON c.competition_key = m.competition_key
    WHERE m.is_knockout AND lower(m.round_label) = 'final' AND c.format <> 'league'
    GROUP BY ALL
), finals_rank AS (
    SELECT *, row_number() OVER (PARTITION BY competition_key, season_label
                                 ORDER BY saldo_final DESC, venceu_ultimo_jogo DESC) AS pos
    FROM finals
)
SELECT competition_key, season_label, team_id, 'liga' AS criterio,
       season_label < (SELECT max(season_label) FROM silver.match m2
                       WHERE m2.competition_key = league_rank.competition_key) AS temporada_encerrada
FROM league_rank WHERE pos = 1
UNION ALL
SELECT competition_key, season_label, team_id, 'final', TRUE
FROM finals_rank WHERE pos = 1;
