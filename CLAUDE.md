# CLAUDE.md — contexto do futpred

Projeto pessoal do Bruno (analista de dados). Responder em **português**.

## O que é
Site de dados de futebol (atletas, times, técnicos) com **algoritmo de previsão de jogos** e um
**fantasy game próprio (futpred Fantasy)**, criado após o anúncio do fim do Cartola (09/12/2026).
Perguntas-alvo: "contra times fechados, na liga, em casa, como o Corinthians rende?",
"fora de casa, que modelos de jogo funcionaram melhor?". Perfil tático de time e técnico no estilo EA FC.

## Decisões fixas
- Python local + **DuckDB** (`data/futpred.duckdb`), camadas bronze/silver/gold.
- Piloto: Brasileirão Série A 2016–2026. Competições em `config/competitions.yaml` (40, com IDs Sofascore).
- Fonte de pesquisa: Sofascore via `curl_cffi`, cache em `bronze.raw_payload` — **uso privado apenas**.
  Odds de fechamento: football-data.co.uk (benchmark).
- Site público = **portfólio**: publica só **análises derivadas**, nunca dado bruto.
  `python -m futpred.export` gera `data/publico.duckdb`; `tests/test_public.py` barra vazamento.
- Fantasy em produção usará API licenciada (API-Football) + Supabase; Sofascore não alimenta o jogo.
- Nada de marcas/escudos de terceiros. Nomes: site **futpred**, jogo **futpred Fantasy**, moeda **predcoins**.

## Mapa do código
- `src/futpred/schema.sql`, `views.sql`, `style.sql` — tabelas silver e views gold (estilo tático por
  percentil na mesma competição/temporada: construção, defesa/PPDA, largura; "fechado" = bloco baixo + posse < 47%).
- `sources/sofascore.py`, `parse_sofascore.py`, `sources/footballdata.py` — coleta e parsing.
- `sources/transfermarkt.py` — dataset aberto transfermarkt-datasets (CC0, até 06/07/2026):
  `python -m futpred.sources.transfermarkt` → valor de mercado, contrato, empresário e transferências
  (`silver.player_snapshot`/`player_transfer`, atletas `tm:<id>`); clubes casados pelos jogos. No site: só análises derivadas com crédito à fonte, sem tabela bruta nem empresários (KAN-72).
- `pipeline.py` — CLI: `discover`, `ingest`, `players`, `managers`, `odds`, `model`, `pergunta`, `fantasy`, `status`.
- `valuation.py` — valor futpred: modelo (idade, posição, clube, minutos/gols 12m) combinado com o último valor
  do Transfermarkt pela incerteza de cada um → `gold.player_value`. `python -m futpred.valuation`.
- `model.py` (Elo + forma, logística multinomial, backtest log loss/Brier), `scoreline.py` (placar Dixon-Coles),
  `analysis.py` (perguntas).
- Camadas: bronze = cru; **silver = conformado** (1 jogo real = 1 linha, views intermediárias em `silver.*`);
  **gold = tabelas finais prontas para o site** (`python -m futpred.gold`, barra jogo duplicado);
  `export.py` só copia a lista `PUBLIC` do gold → `publish.py` envia ao Supabase.
- `demo.py` — base fictícia para testes (`python -m futpred.demo`).
- `app/` — site privado (`streamlit_app.py`) e público (`public_app.py`).
- `src/futpred/fantasy/` — `rules.py` (**fonte única dos valores do jogo**), `scoring.py`, `projection.py`, `pricing.py`.
- Testes: `pytest -q` (39, sem internet).

## Fantasy — regras atuais (resumo; detalhes em `docs/FANTASY.md`)
- Um time por competição; estaduais formam um único jogo. Ligas entre amigos (8–64 times) usam um único
  tipo de competição, formato pontos corridos/mata-mata/copa, ligas rápidas de 1 dia/rodada.
- 11 titulares + técnico (100 predcoins, patrimônio variável), até 7 reservas (1 por posição com titular,
  fora do orçamento, mais baratos que o titular mais barato da posição), até 3 substituições/rodada.
- 7 posições: GOL, LAT, ZAG, VOL, MEI, PON, ATA; atleta pontua pela vaga escalada; GOL só goleiro;
  multiplicador por vaga (GOL 2,0; ZAG/LAT 1,5; demais 1,2). Capitão ×1,5. Estilo tático por rodada.
- Estrela: 1 por participante, +1 por competição vencida (liga de amigos só com 20+ times); compra craque
  mundial, máx. 1 por time, sempre titular, fora do orçamento; trocável, nunca vendido.
- Técnico: V +6, E +2, saldo ±0,5/gol (cap 3) e +2 se o time real jogou no estilo escolhido.
- Regulamento completo (com comentários do Bruno): Claude Doc
  https://claude.ai/artifact/8xZdnN6W2SNCqDPsPuw8ko (abas: regulamento e Clubes).

## Estado e próximos passos
1. **Agora:** rodar a coleta real no PC (Jira KAN-9/KAN-10):
   ```bash
   python -m venv .venv && .venv\Scripts\activate     # Linux/Mac: source .venv/bin/activate
   pip install -e ".[dev]" && pytest -q
   python -m futpred.pipeline ingest BRA_A --seasons 2025   # teste (~80 min)
   python -m futpred.pipeline status
   python -m futpred.pipeline ingest BRA_A                  # 2016+ (~15 h)
   python -m futpred.pipeline players --competition BRA_A --since 2025-01-01
   python -m futpred.pipeline managers
   python -m futpred.pipeline odds BRA_A
   python -m futpred.pipeline model BRA_A --test-seasons 2
   ```
   Feche a coleta antes de abrir o site (DuckDB não lê enquanto outro processo grava).
2. Conferir os códigos de tipo de transferência/ausência (`TRANSFER_TYPE`, `ABSENCE_REASON` em
   `parse_sofascore.py`) contra dados reais.
3. **Calibrar o fantasy** com dados 2025–2026: pesos dos scouts, multiplicadores por posição (médias
   parecidas entre as 7), bônus de estilo do técnico, preços (`pricing.py`: 2 + 0,85 × projeção, 2–20).
4. Pendências do Bruno: chave grátis da API-Football (KAN-55) e conta no Supabase (KAN-57).
5. Cronograma do fantasy: estreia com os estaduais em 10/01/2027; Série A em 27/01/2027.

## Ferramentas e convenções
- GitHub: `Broettogodinho/futpred` (privado). Jira: soccer-analysis.atlassian.net, projeto **KAN**.
- Commits com autor "Bruno". Rodar `pytest -q` antes de commitar.
- Não rodar coleta nem testes pesados na máquina do trabalho.
