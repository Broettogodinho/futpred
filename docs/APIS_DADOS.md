# Relatório de APIs de Dados de Futebol — futpred

**Data do levantamento e testes:** 11/12/2026  
**Objetivo:** Avaliar APIs e fontes de dados para o **futpred** (pesquisa + **futpred Fantasy** em produção), cobrindo futebol em geral, Brasileirão Série A e Estaduais, com foco em **estatísticas granulares de atletas por jogo** ([`src/futpred/fantasy/rules.py`](../src/futpred/fantasy/rules.py)), **termos de uso**, **limites/timers de requisição** e **custos**.

---

## 1. Resumo Executivo

- **Escolha recomendada para produção (melhor custo-benefício global):** **API-Football (`api-sports.io`)**.
  - Coletor implementado e validado (`src/futpred/sources/api_football.py`, comando `python -m futpred.pipeline apif BRA_A`, **54 testes passando** no `pytest -q`).
  - Casamento **100% perfeito** nas temporadas liberadas no plano Free (`2022–2024`: **1.140/1.140 jogos casados**, `0` sem par, `0` duplicatas em `silver.match`).
  - **83 jogos completos de 2024 (22%)** já ingeridos e validados hoje (posse somando ~100 em todos os jogos e `passes.accuracy` batendo exatamente no passe com `Passes accurate` do time; parada segura em **95/100 req/dia**).
  - Descoberta técnica no Free: o parâmetro `ids=` (lote de 20) é bloqueado no Free, então o coletor faz **fallback automático** para `id=<único>` (que já traz `events`, `lineups`, `statistics` e `players` juntos em 1 chamada); no **Pro (US\$ 16/mês)** volta automaticamente para lotes de 20 (`~19 req/temporada`) e libera 2021, 2025, 2026 e 2027.
  - **Ressalvas importantes:** faltam 3 scouts (`ball_recoveries`, `errors_lead_to_shot`, `errors_lead_to_goal`), `/fixtures/statistics` não traz `crosses`/`long_balls` para o `style.sql`, e nos **Estaduais** apenas **Paulistão (`475`)** e **Carioca (`624`)** têm `statistics_players = True` (Gaúcho, Mineiro e demais têm apenas `lineups` e eventos básicos).
- **Melhor alternativa em profundidade de dados:** **Sportmonks API v3**.
  - Validada com token de trial salvo em `.env` (`SPORTMONKS_API_TOKEN`). Devolveu **59 métricas únicas por atleta** em um único jogo — incluindo `BALL_RECOVERY`, `LONG_BALLS`, `TOTAL_CROSSES` e `RATING_BREAKDOWN`.
  - **Ressalva:** modelo cobrado por quantidade de ligas (**€29/mês** para apenas 5 ligas; **€99/mês** para 30 ligas). Fica cara ao expandir para múltiplos estaduais + ligas globais.
- **Descartadas para produção:** **`soccerdata`** (quase todas as fontes quebradas/bloqueadas nos testes de hoje), **ESPN `site.api.espn.com`** (não licenciada + faltam scouts granulares), **football-data.org** (sem scouts granulares por atleta mesmo pagando) e **FootyStats** (sem live scores).

---

## 2. Quadro Comparativo Geral das APIs

| API / Fonte | Licença p/ Produção / Fantasy | Cota Gratuita (Free) | Timer / Rate Limit / Janela | Planos Pagos | Stats de Atleta por Jogo | Status no Teste (11/12/2026) |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| **API-Football** (`api-sports.io`) | ✅ Sim *(nos planos pagos)* | **100 req/dia** *(só temporadas 2022–2024)* | **Free:** 10 req/min · reset diário (00:00 UTC)<br>**Pro:** 300 req/min · 7.500 req/dia<br>**Ultra:** 450 req/min · 75.000 req/dia<br>**Mega:** 900 req/min · 150.000 req/dia | **Pro:** US\$ 16/mês<br>**Ultra:** US\$ 26/mês<br>**Mega:** US\$ 36/mês<br>*(até ~30% off em planos longos)* | **18/21 scouts** do `rules.py` *(Série A, B, Copa BR, Paulistão, Carioca)* | ✅ **Testada e funcionando** (`API_FOOTBALL_KEY` no `.env`) |
| **Sportmonks v3** (`sportmonks.com`) | ✅ Sim *(proíbe revenda de feed bruto; escudos têm direitos próprios)* | **Free:** 2 ligas de teste (Dinamarca/Escócia)<br>**Trial:** **14 dias grátis** *(pede cartão)* | **Starter:** 2.000 req/entidade/hora<br>**Growth:** 2.500 req/entidade/hora<br>**Pro:** 3.000 req/entidade/hora | **Starter:** €29/mês (5 ligas)<br>**Growth:** €99/mês (30 ligas)<br>**Pro:** €249/mês (120 ligas) | **Excelente (59 métricas/atleta)**, inclui `BALL_RECOVERY`, `LONG_BALLS`, `TOTAL_CROSSES` | ✅ **Testada e funcionando** (`SPORTMONKS_API_TOKEN` no `.env`; Brasileirão ainda não incluído no token) |
| **Highlightly** (`highlightly.net` / RapidAPI) | ✅ Sim *(key apenas no backend)* | **100 req/dia** *(algumas ligas top/odds/vídeos restritos no Free)* | Controle por dia/mês via headers (`x-ratelimit-*`); Mega até 100 req/s | A partir de **~US\$ 6/mês** até **~US\$ 46/mês** (Mega: 65.000 req/dia, 950+ ligas) | Box scores e stats de jogadores *(não validado em jogo da Série A)* | ⏳ Não testada *(reserva econômica)* |
| **FootyStats API** (`footystats.org`) | ✅ Sim *(sites, apps, ML/IA, banco privado; proíbe revenda)* | **180 req/hora** *(só Premier League antiga)* + chave pública `key=example` | **Hobby:** 1.800 req/hora<br>**Serious:** 3.600 req/hora<br>**Everything:** 4.500 req/hora | **Hobby:** ~£29,99/mês (50 ligas)<br>**Serious:** ~£69,99/mês (150 ligas)<br>**Everything:** ~£389,99/mês | 65+ métricas agregadas/pós-jogo; **sem live scores** | ⏳ Não testada *(não atende live do Fantasy)* |
| **football-data.org** | ✅ Sim *(Free apenas pessoal/protótipo)* | **10 req/min** (12 ligas incl. BR Série A, **sem atletas**, placar atrasado) | **Free:** 10 req/min<br>**Deep Data:** 30 req/min<br>**Standard:** 60 req/min<br>**Pro:** 120 req/min | **Free+Deep Data:** €29/mês<br>**Add-on Stats:** +€15/mês<br>**Standard:** €49/mês | Apenas básico (escalações, gols, cartões); **sem scouts granulares** | ❌ Descartada p/ Fantasy |
| **AllSportsAPI** (`allsportsapi.com`) | ✅ Sim | **260 req/hora** *(2 ligas aleatórias)* + trial 14 dias nos pagos | **Pagos:** 2.000 req/hora | **European:** US\$ 74/mês<br>**World Wide:** US\$ 111/mês<br>**Ultimate:** US\$ 149/mês | Dados de jogadores e artilheiros *(caro para projeto pessoal)* | ❌ Descartada p/ custo |
| **ESPN** (`site.api.espn.com`) | ❌ **Não licenciada** *(termos Disney/ESPN proíbem coleta/uso comercial)* | Sem chave / sem limite documentado | Sem SLA; sujeita a bloqueio ou mudança sem aviso | Não há plano pago oficial | Apenas **14 campos/atleta** *(faltam passes, dribles, desarmes, interceptações, recuperações, erros)* | ✅ Testada em `bra.1` *(descartada p/ Fantasy)* |
| **`soccerdata` (Python v2026.43.0)** | ❌ Scraping / não oficial | Grátis | Depende de cada site de origem | — | **Quebrado nos testes:** ESPN `KeyError('form')`, Sofascore `403`, Understat `JSONDecodeError`, FBref travou em anti-bot (`uc_driver`), ClubElo timeout | ❌ **Testada e descartada** |

---

## 3. Detalhamento Técnico — API-Football (Foco Principal)

### 3.1. Status da conta e configuração local
- **Chave ativa:** gravada em `.env` como `API_FOOTBALL_KEY` *(não versionada)*.
- **Plano atual:** `Free` (`active=True`), limite de **100 requisições/dia** e **10 requisições/minuto**.
- **Temporadas liberadas no Free:** `2022`, `2023` e `2024` (`2025` e `2026` retornam erro de plano e exigem upgrade para **Pro**).
- **Saldo após testes de 11/12/2026:** **93 / 100 requisições** disponíveis no dia.
- **Histórico da conta anterior (`brunobroettogodinho@yahoo.com.br`):** permaneceu `Suspended`; pedido de revisão manual ficou registrado no AI Bot do dashboard (chat humano ao vivo é restrito a usuários pagos, seg–sex 7h–16h UTC / 4h–13h BRT). Como uma nova conta ativa já está operacional, não dependemos mais desse chamado.

### 3.2. Cobertura de Competições Brasileiras (Validada via `/leagues?country=Brazil`)
Total listado no país: **109 competições**. Abaixo as principais relevantes para o `futpred`:

| Competição | League ID | Stats de Time (`statistics_fixtures`) | Stats de Atleta (`statistics_players`) | Escalação (`lineups`) | Observação |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Brasileirão Série A** | `71` | ✅ (2024–2026) | ✅ (2024–2026) | ✅ | Validado em `Bahia 2-0 Atlético-GO` (`fixture_id=1180727`) |
| **Brasileirão Série B** | `72` | ✅ (2024–2026) | ✅ (2024–2026) | ✅ | Completo |
| **Copa do Brasil** | `73` | ✅ (2024–2026) | ✅ (2024–2026) | ✅ | Completo |
| **Paulista - A1** | `475` | ✅ (2024–2026) | ✅ (2024–2026) | ✅ | Validado em `Palmeiras vs Santos` (`fixture_id=1190417`) |
| **Carioca - 1** | `624` | ✅ (2025–2026) | ✅ (2025–2026) | ✅ | Completo a partir de 2025 (`False` em 2024) |
| **Pernambucano - 1** | `622` | 🟡 só 2025 | 🟡 só 2025 | ✅ | `False` em 2024 e 2026 |
| **Gaúcho - 1** | `477` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |
| **Mineiro - 1** | `629` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |
| **Baiano - 1** | `602` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |
| **Catarinense - 1** | `604` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |
| **Paranaense - 1** | `606` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |
| **Cearense - 1** | `609` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |
| **Copa do Nordeste** | `612` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |
| **Supercopa do Brasil** | `632` | ❌ | ❌ | ✅ | Apenas escalação + eventos básicos |

### 3.3. Mapeamento dos Scouts do `futpred Fantasy` (`rules.py`) na API-Football
Endpoint: `GET https://v3.football.api-sports.io/fixtures/players?fixture={fixture_id}`

| Scout (`rules.py`) | Campo na API-Football | Status | Nota de Implementação |
| :--- | :--- | :---: | :--- |
| Gol (`goals`) | `goals.total` | ✅ | Tratar `null` como `0` |
| Assistência (`assists`) | `goals.assists` | ✅ | Tratar `null` como `0` |
| Chute no alvo (`shots_on_target`) | `shots.on` | ✅ | Tratar `null` como `0` |
| Chute fora/bloqueado (`shots_off`) | `(shots.total or 0) - (shots.on or 0)` | ✅ | Derivado |
| Passe-chave (`key_passes`) | `passes.key` | ✅ | Tratar `null` como `0` |
| Passe certo (`passes_accurate`) | `passes.accuracy` | ✅ | **Atenção:** vem como string com a **contagem** (ex.: `"31"`), não % — converter com `int()` |
| Drible certo (`dribbles_won`) | `dribbles.success` | ✅ | Tratar `null` como `0` |
| Drible errado (`dribbles_lost`) | `(dribbles.attempts or 0) - (dribbles.success or 0)` | ✅ | Derivado |
| Desarme (`tackles`) | `tackles.total` | ✅ | Também há `tackles.blocks` e `duels.won` |
| Interceptação (`interceptions`) | `tackles.interceptions` | ✅ | Tratar `null` como `0` |
| **Recuperação (`ball_recoveries`)** | — | ❌ | **Não existe na API-Football** |
| Falta sofrida (`fouls_suffered`) | `fouls.drawn` | ✅ | Tratar `null` como `0` |
| Falta cometida (`fouls_committed`) | `fouls.committed` | ✅ | Tratar `null` como `0` |
| Amarelo (`yellow_cards`) | `cards.yellow` | ✅ | Inteiro |
| Vermelho (`red_cards`) | `cards.red` | ✅ | Inteiro |
| **Erro que gerou chute (`errors_lead_to_shot`)** | — | ❌ | **Não existe na API-Football** |
| **Erro que gerou gol (`errors_lead_to_goal`)** | — | ❌ | **Não existe na API-Football** |
| Defesa GK (`saves_gk`) | `goals.saves` | ✅ | Aplicar apenas se `games.position == "G"` |
| Gol sofrido GK (`conceded_gk`) | `goals.conceded` | ✅ | Aplicar se `games.position == "G"` e `minutes >= 60` |
| Jogou 60+ (`played_60`) | `games.minutes >= 60` | ✅ | Derivado |
| Sem sofrer gol (`clean_sheet`) | `games.minutes >= 60` e `goals.conceded == 0` | ✅ | Derivado por posição (`G`, `D`, `M`, `F`) |

- **Campos extras úteis disponíveis:** `games.rating`, `games.captain`, `games.substitute`, `duels.total`, `duels.won`, `tackles.blocks`, `dribbles.past`, `penalty.{won, commited, scored, missed, saved}`.
- **Estatísticas de time (`/fixtures/statistics`):** traz `Ball Possession`, `Total passes`, `Passes accurate`, `Passes %`, `Total Shots`, `Shots on Goal`, `Shots off Goal`, `Blocked Shots`, `Shots insidebox/outsidebox`, `Fouls`, `Corner Kicks`, `Offsides`, `Goalkeeper Saves`, `expected_goals` e `goals_prevented`. **Não traz** `crosses` nem `long_balls` (usados atualmente em `src/futpred/style.sql`).

### 3.4. Regras de Requisições, Rate Limit e Planejamento de Cota
- **Headers de controle retornados em toda resposta:**
  - `x-ratelimit-requests-limit` / `x-ratelimit-requests-remaining` (cota diária)
  - `x-ratelimit-limit` / `x-ratelimit-remaining` (cota por minuto)
- **Consumo por rodada (ex.: 10 jogos da Série A):**
  - `1` req `/fixtures?league=71&season=YYYY` (traz todos os 380 jogos da temporada de uma vez)
  - `10` req `/fixtures/players?fixture={id}`
  - `10` req `/fixtures/statistics?fixture={id}`
  - **Total:** **21 req/rodada completa** (ou **11 req/rodada** se buscar apenas placar + atletas).
- **Capacidade por plano:**
  - **Free (100 req/dia, 10 req/min):** ~4 rodadas completas por dia (pausando ~6,5 s entre chamadas ou esperando janela de 60 s quando `x-ratelimit-remaining <= 1`).
  - **Pro (7.500 req/dia, 300 req/min):** 1 temporada inteira (380 jogos × 2 endpoints + 1 lista = **761 req**) consome apenas **~10% da cota de 1 único dia**.

---

## 4. Detalhamento Técnico — Sportmonks v3 (Alternativa Premium Validada)

- **Token salvo em `.env`:** `SPORTMONKS_API_TOKEN` (trial de 14 dias iniciado em 11/12/2026).
- **Ligas atualmente liberadas no token (6):** Premier League (`8`), Bundesliga (`82`), Superliga Dinamarca (`271`), Premiership Escócia (`501`) + 2 play-offs (`513`, `1659`). Brasileirão Série A não estava selecionado nas ligas desse token.
- **Teste real (`Tottenham vs Arsenal`, `fixture_id=19722064`, 06/12/2026):**
  - Retornou **59 métricas únicas por atleta**, incluindo todos os 18 scouts da API-Football **+** `BALL_RECOVERY`, `LONG_BALLS`, `TOTAL_CROSSES`, `ACCURATE_CROSSES`, `PASSES_IN_FINAL_THIRD`, `BIG_CHANCES_CREATED`, `RATING_BREAKDOWN`.
  - No nível do time (`statistics`), retornou 6 tipos, mas os demais podem ser agregados a partir dos 59 campos dos jogadores.
- **Lembrete financeiro:** se decidir seguir **apenas com a API-Football**, **cancelar o trial da Sportmonks antes de 25/12/2026** para evitar a cobrança de €29/mês.

---

## 5. O Que Precisa Ser Feito (Checklist do Projeto)

### A. Decisões de Regra / Produto (antes de codar o coletor)
- [ ] **Definir os 3 scouts ausentes na API-Football (`src/futpred/fantasy/rules.py`):**
  - Decidir se remove `ball_recoveries`, `errors_lead_to_shot` e `errors_lead_to_goal` do Fantasy de produção ou se substitui por métricas que a API-Football entrega (`duels.won`, `tackles.blocks`, `penalty.won`, `penalty.commited`, `penalty.saved`).
- [ ] **Definir escopo dos Estaduais (estreia 10/01/2027):**
  - Opção 1: Estrear o Fantasy completo apenas com **Paulistão (`475`) + Carioca (`624`)** (únicos estaduais com `statistics_players = True` na API-Football).
  - Opção 2: Incluir Gaúcho/Mineiro com pontuação simplificada (eventos: gols, assistências, cartões, minutos, sem sofrer gol) ou complementar com outra fonte.
- [ ] **Ajustar `src/futpred/style.sql` para a API-Football:**
  - Como `/fixtures/statistics` não tem `crosses` e `long_balls`, definir proxy para `construcao` e `largura` (ex.: `Ball Possession`, `Total passes`, `Passes %`, `Corner Kicks`, `Shots insidebox/outsidebox`, `expected_goals`).

### B. Implementação Técnica (API-Football no `futpred`)
- [x] Atualizar `src/futpred/schema.sql` (`silver.team_xref` + 4 colunas em `silver.team_match_stats`: `shots_inside_box`, `shots_outside_box`, `shots_blocked`, `gk_saves`) e `config/competitions.yaml` (`api_football_league: 71` em `BRA_A`).
- [x] Criar `src/futpred/sources/api_football.py`:
  - Lê `API_FOOTBALL_KEY` do `.env` (sem imprimir).
  - Respeita intervalo ≥ 6,5 s, retry em 429, checagem de `/status` e parada segura em **95 req/dia**.
  - Cache idempotente em `bronze.raw_payload` (`source='api-football'`) + fallback automático `ids=` (Pro) → `id=` (Free).
  - `parse_fixture()` puro (sem I/O) mapeando `/fixtures` para `silver.match` (apenas `UPDATE`, sem duplicar), `silver.manager`, `silver.player`, `silver.team_match_stats` (`period='ALL'`) e `silver.player_match_stats`.
  - Validado em 6 jogos reais que `passes.accuracy` é a contagem exata de passes certos (bate 100% com `Passes accurate` do time).
- [x] Adicionar comando `apif` em `src/futpred/pipeline.py` (`python -m futpred.pipeline apif BRA_A [--seasons ...]`).
- [x] Criar testes unitários sem internet em `tests/test_api_football.py` + `tests/fixtures/api_football_fixture.json` (**54 passed** no `pytest -q`).
- [x] Primeira carga real validada em `data/futpred.duckdb` (11/12/2026): **1.140/1.140 jogos casados** em 2022–2024 (`sem_par=0`), **83 jogos completos de 2024 (22%)** atualizados (`166` linhas em `team_match_stats`, `3.787` em `player_match_stats`, `647` atletas, `25` técnicos, `26` equivalências em `team_xref`), `0` duplicatas e `0` inconsistências de posse.
- [ ] Completar a carga de 2024–2022 (rodando `python -m futpred.pipeline apif BRA_A --seasons 2024 2023 2022` nos próximos dias no Free, ou de uma vez ao ativar o Pro para incluir também 2021, 2025 e 2026).
- [ ] Rodar `pipeline fantasy pontuar` na base 2024 ingerida para calibrar médias por vaga (`SLOT_MULT` em `rules.py`).

### C. Operacional e Segurança
- [ ] **Rotacionar chaves antes de produção:** como `API_FOOTBALL_KEY` e `SPORTMONKS_API_TOKEN` foram enviadas em chat durante os testes, gerar novas chaves nos dashboards antes de subir o Fantasy em produção/Supabase.
- [ ] **Cancelar trial da Sportmonks antes de 25/12/2026** (caso opte definitivamente pela API-Football).
- [ ] **Contratar API-Football Pro (US\$ 16/mês)** na virada de dezembro/janeiro (antes da estreia de **10/01/2027**), para liberar as temporadas `2025`/`2026`/`2027` e cota de `7.500 req/dia`.
