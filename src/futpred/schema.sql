-- =====================================================================
-- futpred — schema DuckDB
-- bronze : JSON cru de cada fonte (reprocessável sem nova requisição)
-- silver : tabelas normalizadas, independentes de fonte
-- gold   : views agregadas (atleta-temporada, time-temporada, features)
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;

-- ---------------------------------------------------------------- BRONZE
CREATE TABLE IF NOT EXISTS bronze.raw_payload (
    source      VARCHAR NOT NULL,          -- 'sofascore', 'transfermarkt', ...
    endpoint    VARCHAR NOT NULL,          -- caminho requisitado
    fetched_at  TIMESTAMP NOT NULL,
    status_code INTEGER,
    payload     JSON,
    PRIMARY KEY (source, endpoint)
);

-- Arquivos crus (CSV etc.), uma linha por VERSÃO do conteúdo: se o arquivo mudar
-- na origem, a versão anterior continua aqui (sha256 diferente).
CREATE TABLE IF NOT EXISTS bronze.raw_file (
    source      VARCHAR NOT NULL,          -- 'football-data.co.uk'
    url         VARCHAR NOT NULL,          -- de onde veio (URL ou caminho local)
    sha256      VARCHAR NOT NULL,
    fetched_at  TIMESTAMP NOT NULL,        -- primeira vez que esta versão foi vista
    n_bytes     BIGINT,
    content     VARCHAR,
    PRIMARY KEY (source, url, sha256)
);

-- ---------------------------------------------------------------- DIMENSÕES
CREATE TABLE IF NOT EXISTS silver.competition (
    competition_key  VARCHAR PRIMARY KEY,  -- ex.: 'BRA_A'
    name             VARCHAR,
    country          VARCHAR,
    tier             INTEGER,
    format           VARCHAR,              -- 'league' | 'cup' | 'state' | 'continental'
    sofascore_ut_id  INTEGER
);

CREATE TABLE IF NOT EXISTS silver.season (
    source            VARCHAR,
    source_season_id  BIGINT,
    competition_key   VARCHAR,
    season_label      VARCHAR,             -- '2024' ou '24/25'
    PRIMARY KEY (source, source_season_id)
);

CREATE TABLE IF NOT EXISTS silver.team (
    team_id          VARCHAR PRIMARY KEY,  -- id interno: 'sofa:1963'
    name             VARCHAR,
    country          VARCHAR,
    sofascore_id     BIGINT,
    transfermarkt_id BIGINT,
    footballdata_name VARCHAR              -- nome usado no football-data.co.uk
);

CREATE TABLE IF NOT EXISTS silver.team_xref (
    source          VARCHAR,   -- 'api-football'
    source_team_id  BIGINT,    -- id do time na API-Football
    team_id         VARCHAR,   -- id interno já usado em silver.match (fdo:... / fdc:...)
    PRIMARY KEY (source, source_team_id, team_id)
);

-- 1. Dados pessoais (snapshot: guarda histórico de valor/contrato/clube)
CREATE TABLE IF NOT EXISTS silver.player (
    player_id          VARCHAR PRIMARY KEY, -- 'sofa:12345'
    name               VARCHAR,
    birth_date         DATE,
    height_cm          INTEGER,
    weight_kg          INTEGER,             -- nenhuma fonte grande tem; ver README
    preferred_foot     VARCHAR,
    position_main      VARCHAR,
    position_secondary VARCHAR,
    sofascore_id       BIGINT,
    transfermarkt_id   BIGINT
);

CREATE TABLE IF NOT EXISTS silver.player_snapshot (
    player_id          VARCHAR,
    snapshot_date      DATE,
    source             VARCHAR,
    team_id            VARCHAR,
    market_value_eur   BIGINT,
    joined_date        DATE,
    contract_until     DATE,
    agent              VARCHAR,
    PRIMARY KEY (player_id, snapshot_date, source)
);

-- Histórico de transferências (base para empréstimos)
CREATE TABLE IF NOT EXISTS silver.player_transfer (
    player_id      VARCHAR,
    source         VARCHAR,
    transfer_date  DATE,
    from_team_id   VARCHAR,
    from_team_name VARCHAR,
    to_team_id     VARCHAR,
    to_team_name   VARCHAR,
    transfer_type  VARCHAR,                 -- 'loan' | 'loan_return' | 'transfer' | 'free' | 'other'
    fee_eur        BIGINT,
    PRIMARY KEY (player_id, source, transfer_date, to_team_id)
);

-- Técnicos
CREATE TABLE IF NOT EXISTS silver.manager (
    manager_id          VARCHAR PRIMARY KEY, -- 'sofa:794'
    name                VARCHAR,
    birth_date          DATE,
    nationality         VARCHAR,
    preferred_formation VARCHAR,
    sofascore_id        BIGINT
);

-- Conquistas carregadas de fora (Transfermarkt etc.); as derivadas ficam em gold.titles
CREATE TABLE IF NOT EXISTS silver.trophy (
    team_id          VARCHAR,
    competition_name VARCHAR,
    season_label     VARCHAR,
    source           VARCHAR
);

CREATE TABLE IF NOT EXISTS silver.player_injury (
    player_id     VARCHAR,
    source        VARCHAR,
    injury        VARCHAR,
    date_from     DATE,
    date_until    DATE,
    days_out      INTEGER,
    games_missed  INTEGER
);

-- ---------------------------------------------------------------- FATOS
CREATE TABLE IF NOT EXISTS silver.match (
    match_id         VARCHAR PRIMARY KEY,   -- 'sofa:11352312'
    source           VARCHAR,
    competition_key  VARCHAR,
    season_label     VARCHAR,
    kickoff_utc      TIMESTAMP,
    round_label      VARCHAR,
    is_knockout      BOOLEAN,               -- mata-mata
    home_team_id     VARCHAR,
    away_team_id     VARCHAR,
    home_goals       INTEGER,
    away_goals       INTEGER,
    home_goals_ht    INTEGER,
    away_goals_ht    INTEGER,
    status           VARCHAR,
    winner_code      INTEGER,               -- 1 mandante, 2 visitante, 3 empate (inclui pênaltis)
    home_formation   VARCHAR,               -- '4-3-3'
    away_formation   VARCHAR,
    home_manager_id  VARCHAR,
    away_manager_id  VARCHAR,
    has_team_stats   BOOLEAN DEFAULT FALSE, -- flags de completude
    has_player_stats BOOLEAN DEFAULT FALSE
);

-- 3. Dados de time por jogo (1 linha por time por jogo por período)
--    period: 'ALL' (jogo todo) | '1ST' (1º tempo) | '2ND' (2º tempo)
CREATE TABLE IF NOT EXISTS silver.team_match_stats (
    match_id            VARCHAR,
    team_id             VARCHAR,
    period              VARCHAR DEFAULT 'ALL',
    is_home             BOOLEAN,
    possession_pct      DOUBLE,
    shots               INTEGER,
    shots_on_target     INTEGER,
    big_chances         INTEGER,
    big_chances_missed  INTEGER,
    corners             INTEGER,
    fouls               INTEGER,
    offsides            INTEGER,
    yellow_cards        INTEGER,
    red_cards           INTEGER,
    passes              INTEGER,
    passes_accurate     INTEGER,
    long_balls          INTEGER,
    long_balls_accurate INTEGER,
    crosses             INTEGER,
    tackles             INTEGER,
    interceptions       INTEGER,
    expected_goals      DOUBLE,
    penalties_scored    INTEGER,
    penalties_missed    INTEGER,
    PRIMARY KEY (match_id, team_id, period)
);

ALTER TABLE silver.team_match_stats ADD COLUMN IF NOT EXISTS shots_inside_box INTEGER;
ALTER TABLE silver.team_match_stats ADD COLUMN IF NOT EXISTS shots_outside_box INTEGER;
ALTER TABLE silver.team_match_stats ADD COLUMN IF NOT EXISTS shots_blocked INTEGER;
ALTER TABLE silver.team_match_stats ADD COLUMN IF NOT EXISTS gk_saves INTEGER;

-- 2. Dados de jogo do atleta (1 linha por atleta por jogo)
CREATE TABLE IF NOT EXISTS silver.player_match_stats (
    match_id               VARCHAR,
    player_id              VARCHAR,
    team_id                VARCHAR,
    is_starter             BOOLEAN,
    minutes                INTEGER,
    position_played        VARCHAR,
    passes_total           INTEGER,
    passes_accurate        INTEGER,
    key_passes             INTEGER,
    assists                INTEGER,
    shots_on_target        INTEGER,
    shots_off_target       INTEGER,
    shots_blocked          INTEGER,
    dribbles_attempted     INTEGER,
    dribbles_won           INTEGER,
    tackles                INTEGER,
    ball_recoveries        INTEGER,
    interceptions          INTEGER,
    fouls_committed        INTEGER,
    fouls_suffered         INTEGER,
    errors_lead_to_shot    INTEGER,
    errors_lead_to_goal    INTEGER,
    saves                  INTEGER,                -- defesas (goleiro)
    goals                  INTEGER,
    yellow_cards           INTEGER,
    red_cards              INTEGER,
    rating                 DOUBLE,
    PRIMARY KEY (match_id, player_id)
);

-- Participação por jogo vinda do Transfermarkt (escalação + eventos): só minutos/gols/cartões.
-- Fica fora de player_match_stats para não entrar nos percentis de scouts; junta-se à
-- API-Football na view silver.player_appearance (views.sql).
CREATE TABLE IF NOT EXISTS silver.tm_player_match (
    match_id      VARCHAR,
    player_id     VARCHAR,                  -- 'tm:<id>'
    team_id       VARCHAR,
    is_starter    BOOLEAN,
    minutes       INTEGER,                  -- 90 ou minuto da substituição (acréscimos ignorados)
    position      VARCHAR,
    goals         INTEGER,
    assists       INTEGER,
    yellow_cards  INTEGER,
    red_cards     INTEGER,
    PRIMARY KEY (match_id, player_id)
);

-- Ausências por jogo (lesão / suspensão) — base para "jogos perdidos"
CREATE TABLE IF NOT EXISTS silver.match_absence (
    match_id   VARCHAR,
    player_id  VARCHAR,
    team_id    VARCHAR,
    reason     VARCHAR,                     -- 'injury' | 'suspension' | 'other'
    PRIMARY KEY (match_id, player_id)
);

-- Odds de fechamento (benchmark do modelo)
CREATE TABLE IF NOT EXISTS silver.match_odds (
    source        VARCHAR,
    league        VARCHAR,
    season_label  VARCHAR,
    match_date    DATE,
    home_name     VARCHAR,
    away_name     VARCHAR,
    home_goals    INTEGER,
    away_goals    INTEGER,
    odds_home     DOUBLE,
    odds_draw     DOUBLE,
    odds_away     DOUBLE,
    match_id      VARCHAR                   -- preenchido após casamento de nomes
);

-- 3.1 Financeiro (fase 3 — carga manual / PDF)
CREATE TABLE IF NOT EXISTS silver.club_finance (
    team_id        VARCHAR,
    fiscal_year    INTEGER,
    line_type      VARCHAR,                 -- 'revenue' | 'debt' | 'asset'
    category       VARCHAR,                 -- origem: TV, bilheteria, transferências, bancos...
    amount_brl     DOUBLE,
    source_doc     VARCHAR
);

CREATE TABLE IF NOT EXISTS silver.transfer_ban (
    team_id     VARCHAR,
    date_start  DATE,
    date_end    DATE,
    scope       VARCHAR,
    source      VARCHAR
);
