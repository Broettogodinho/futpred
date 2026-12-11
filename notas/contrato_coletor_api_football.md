# Contrato do coletor API-Football (para o Antigravity)

Escrito por Claude Code em 11/12/2026. Leia tudo antes de codar. Projeto: `futpred` (Python + DuckDB,
camadas bronze → silver → gold). Regras gerais em `CLAUDE.md`.

## Objetivo

Trazer **estatísticas por jogo** (time e atleta), **escalação/formação** e **técnico** do Brasileirão
Série A, da API-Football. **No plano Free só 2022, 2023 e 2024 estão liberadas** (2025/2026 exigem o
plano Pro — ver `docs/APIS_DADOS.md`). Comece por **2024** e depois 2023 e 2022; para destravar o perfil tático (estilo EA FC),
a análise estilo × estilo e o encaixe de estilos na previsão.

O resto do projeto (views em `src/futpred/style.sql` e `views.sql`, `export.py`, site) **já lê** as tabelas
`silver.*` abaixo. O coletor só precisa preencher essas tabelas corretamente — não criar tabelas paralelas.

## Regra nº 1 — NÃO duplicar jogos

`silver.match` já tem **todos** os jogos de 2016–2026 (380 por temporada), com placar:

| Temporadas | `source`              | formato do `match_id`               | formato do `team_id`        |
|------------|-----------------------|-------------------------------------|-----------------------------|
| 2016–2022  | `football-data`       | `fdc:BRA:<data>:<casa>:<fora>`      | `fdo:<id>` (via aliases) ou `fdc:<nome>` |
| 2023–2026  | `football-data.org`   | `fdo:<id>`                          | `fdo:<id>`                  |

O silver é **conformado**: um jogo real = uma linha em `silver.match`. O gold (`futpred.gold`) **se recusa a
construir** se encontrar o mesmo jogo duas vezes (`gold.check_silver`).

**Portanto:** para cada fixture da API-Football, encontre o jogo **já existente** em `silver.match`
(mesma `competition_key='BRA_A'`, mesma `season_label`, mesmos dois times, data do jogo com tolerância de
±2 dias — jogos adiados mudam de data) e grave as estatísticas **com o `match_id` existente**.
Fixture sem par: registre em log (`logs/apif_sem_par.csv`) e **não** insira em `silver.match`.

## Regra nº 2 — times: tabela de equivalência

Crie (em `src/futpred/schema.sql`, `CREATE TABLE IF NOT EXISTS`):

```sql
CREATE TABLE IF NOT EXISTS silver.team_xref (
    source          VARCHAR,   -- 'api-football'
    source_team_id  BIGINT,    -- id do time na API-Football
    team_id         VARCHAR,   -- id interno já usado em silver.match (fdo:... / fdc:...)
    PRIMARY KEY (source, source_team_id, team_id)
);
```

- Um time da API pode mapear para **mais de um** `team_id` interno (ex.: `fdc:...` em 2021–2022 e
  `fdo:...` em 2023+). Por isso a PK inclui `team_id`.
- Monte o casamento por nome normalizado (use `futpred.sources.footballdata.norm`) + `config/team_aliases.csv`,
  e **confirme** pelo calendário: na temporada, o par (casa, fora) + data tem de bater com `silver.match`.
- Atenção aos clássicos de nome parecido: Atlético-MG ≠ Athletico-PR (Paranaense), Botafogo-RJ ≠ Botafogo-SP.
- Nunca sobrescreva `silver.team`. Não crie `team_id` `apif:` para times que já existem.

## Bronze (dado cru) — obrigatório

Toda resposta da API vai **como veio** para `bronze.raw_payload`
(`source='api-football'`, `endpoint` = caminho + query ordenada, `fetched_at`, `status_code`, `payload` JSON),
antes de qualquer parsing. Antes de chamar a API, verifique o cache: **se o endpoint já está em bronze com
status 200, não chame de novo** (o plano grátis tem 100 requisições/dia). Siga o padrão de
`src/futpred/sources/footballdata_org.py` (cliente com cache, intervalo entre chamadas, retry em 429).

## Limites do plano grátis e estratégia de chamadas

- 100 requisições/dia e ~10/minuto (use intervalo ≥ 6,5 s). Cheque `GET /status` no início e **pare**
  quando `requests.current` chegar a ~95.
- Por temporada:
  1. `GET /fixtures?league=71&season=YYYY` → 1 chamada, lista os 380 fixtures (ids, data, times).
  2. `GET /fixtures?ids=ID1-ID2-...-ID20` → até **20 fixtures por chamada**, e cada fixture já vem com
     `events`, `lineups`, `statistics` e `players`. **~19 chamadas por temporada.**
- Free: 2022–2024 ≈ 60 chamadas → cabe em 1 dia. Ordem: **2024 primeiro** (validar), depois 2023 e 2022.
- Confirme na primeira chamada que `/fixtures?ids=` traz `statistics` e `players` preenchidos. Se não trouxer,
  caia para `/fixtures/statistics` + `/fixtures/players` por jogo (2 chamadas por jogo → ~4 dias por temporada no Free).
- O plano grátis pode bloquear alguma temporada mesmo com cobertura `true`. Se a resposta vier com
  `errors` de plano, registre e siga para a próxima — não tente contornar.

## Mapeamento para o silver

### `silver.match` (só UPDATE no jogo existente)
| coluna             | de onde vem                                                        |
|--------------------|--------------------------------------------------------------------|
| `home_formation`, `away_formation` | `lineups[].formation` (ex.: `"4-2-3-1"`)           |
| `home_manager_id`, `away_manager_id` | `apif:<lineups[].coach.id>`                       |
| `has_team_stats`   | `true` se `statistics` veio com os dois times                      |
| `has_player_stats` | `true` se `players` veio com os dois times                         |

Não altere placar, data nem times de `silver.match`.

### `silver.manager` (INSERT OR IGNORE)
`manager_id='apif:<coach.id>'`, `name=coach.name`.

### `silver.team_match_stats` (1 linha por time por jogo, `period='ALL'`)
A API só dá o jogo todo — **não** grave `1ST`/`2ND`.

| coluna             | origem (`statistics[].statistics[].type`)                 |
|--------------------|-----------------------------------------------------------|
| `possession_pct`   | `Ball Possession` (`"55%"` → 55.0)                        |
| `shots`            | `Total Shots`                                             |
| `shots_on_target`  | `Shots on Goal`                                           |
| `corners`          | `Corner Kicks`                                            |
| `fouls`            | `Fouls`                                                   |
| `offsides`         | `Offsides`                                                |
| `yellow_cards`, `red_cards` | `Yellow Cards`, `Red Cards`                      |
| `passes`           | `Total passes`                                            |
| `passes_accurate`  | `Passes accurate`                                         |
| `expected_goals`   | `expected_goals` (pode vir nulo)                          |
| `tackles`          | **soma** de `players[].statistics[0].tackles.total` do time |
| `interceptions`    | **soma** de `players[].statistics[0].tackles.interceptions` do time |
| `big_chances`, `big_chances_missed`, `long_balls`, `long_balls_accurate`, `crosses` | **NULL** (a API não tem) |
| `penalties_scored`, `penalties_missed` | soma de `players[].statistics[0].penalty.scored` / `.missed` |

Valores `null` da API viram **NULL no silver** (não zero) — "não medido" é diferente de "zero". Quem pontua
(o fantasy) trata NULL como 0 na hora do cálculo; o silver guarda o dado fiel. Adicione também estas colunas (via
`ALTER TABLE silver.team_match_stats ADD COLUMN IF NOT EXISTS ...` em `schema.sql`), que o modelo de
estilo vai usar para verticalidade e altura de bloco:

- `shots_inside_box INTEGER` ← `Shots insidebox`
- `shots_outside_box INTEGER` ← `Shots outsidebox`
- `shots_blocked INTEGER` ← `Blocked Shots`
- `gk_saves INTEGER` ← `Goalkeeper Saves`

### `silver.player` (INSERT OR IGNORE) e `silver.player_match_stats`
`player_id='apif:<player.id>'`. Em `player_match_stats`, `team_id` = o id **interno** do time (via `team_xref`).

| coluna               | origem (`players[].players[].statistics[0]`) |
|----------------------|----------------------------------------------|
| `is_starter`         | `not games.substitute`                       |
| `minutes`            | `games.minutes`                              |
| `position_played`    | `games.position` (`G`, `D`, `M`, `F`)        |
| `rating`             | `games.rating` (string → float)              |
| `passes_total`, `key_passes`, `passes_accurate` | `passes.total`, `passes.key`, `passes.accuracy` (**atenção:** na API `accuracy` costuma ser a **quantidade** de passes certos; confira em 2–3 jogos contra `Passes accurate` do time) |
| `assists`, `goals`, `saves` | `goals.assists`, `goals.total`, `goals.saves` |
| `shots_on_target`    | `shots.on`; `shots_off_target` = `shots.total - shots.on` |
| `dribbles_attempted`, `dribbles_won` | `dribbles.attempts`, `dribbles.success` |
| `tackles`, `interceptions` | `tackles.total`, `tackles.interceptions` |
| `fouls_committed`, `fouls_suffered` | `fouls.committed`, `fouls.drawn` |
| `yellow_cards`, `red_cards` | `cards.yellow`, `cards.red` |
| `ball_recoveries`, `errors_lead_to_shot`, `errors_lead_to_goal`, `shots_blocked` | NULL |

Atleta que não entrou (minutes nulo) → `minutes = 0`, demais estatísticas NULL.
No silver, `passes.accuracy` da API é a **contagem** de passes certos (string, ex. `"31"`) → `int`.

## Onde fica o código

- `src/futpred/sources/api_football.py` (cliente + cache em bronze + `ingest`) e, se preferir separar,
  `parse_api_football.py` com `parse_fixture(payload)` puro, sem I/O, para testar.
- `config/competitions.yaml`, em `BRA_A`: `api_football_league: 71`.
- `.env`: `API_FOOTBALL_KEY` já existe. Leia como em `footballdata_org.api_key()`. **Nunca** imprima a chave.
- `src/futpred/pipeline.py`: comando `apif`, por exemplo
  `python -m futpred.pipeline apif BRA_A --seasons 2026`, que no final imprime quantos jogos foram casados,
  quantos ficaram sem par e quantas requisições foram usadas.
- Idempotente: rodar duas vezes não duplica nada. Use `INSERT OR REPLACE` nas tabelas de fato com PK.

## Testes (obrigatório; sem internet)

`tests/test_api_football.py`, no padrão de `tests/test_footballdata_org.py`:
- um payload de fixture mínimo salvo em `tests/fixtures/` (escrito à mão ou recortado de 1 jogo real);
- `parse_fixture` → linhas de time e de atleta com os valores esperados;
- ingestão com sessão falsa: cache em bronze (segunda execução não chama a API), casamento com um
  `silver.match` existente, `has_team_stats` marcado e **nenhuma linha nova em `silver.match`**.

Rode `pytest -q` (hoje são 48 testes passando) antes de commitar.

## Como validar depois da carga

```sql
-- cobertura por temporada (esperado: ~100% a partir de 2021)
SELECT season_label, count(*) jogos, avg(has_team_stats::INT) pct_stats,
       avg((home_formation IS NOT NULL)::INT) pct_formacao
FROM silver.match WHERE competition_key='BRA_A' GROUP BY 1 ORDER BY 1;

-- nada duplicado: tem que continuar 380 por temporada
SELECT season_label, count(*) FROM silver.match WHERE competition_key='BRA_A' GROUP BY 1;

-- posse dos dois times soma ~100
SELECT match_id, sum(possession_pct) FROM silver.team_match_stats GROUP BY 1
HAVING abs(sum(possession_pct) - 100) > 2;
```

Depois rode `python -m futpred.pipeline status` e avise o Bruno. O Claude Code cuida do resto
(perfil tático, estilo × estilo, export e site).

## Não fazer

- Não fazer scraping nem automação de navegador (Selenium, SeleniumBase, Playwright) de nenhum site,
  e não tentar contornar bloqueios (403, captcha, limites de plano). Fontes só por API oficial.
- Não criar contas novas em APIs para ganhar cota.
- Não publicar dado bruto: o export público (`futpred.export`) só leva análise derivada, e
  `tests/test_public.py` garante isso.
- Não mexer em `src/futpred/scoreline.py`, `export.py`, `style.sql` nem em `web/`. Essas partes estão
  com o Claude Code.
- Commits com autor "Bruno". Não commitar `.env`, `data/` nem `downloaded_files/`.

## Atualização (11/12/2026, depois do relatório `docs/APIS_DADOS.md`)

- Escopo Free: **2022–2024**. 2025–2026 (e 2027 ao vivo) entram quando o Bruno contratar o plano Pro.
- O perfil tático vai usar proxies para `long_balls`/`crosses` (a API não tem) — isso é com o Claude Code,
  em `style.sql`. O coletor só precisa preencher o que a API tem, com NULL no resto.
