# Backlog futpred

Espelho do Jira: https://soccer-analysis.atlassian.net (projeto KAN, épicos KAN-1 a KAN-8, tarefas KAN-9 a KAN-50).
O Jira é a fonte da verdade; este arquivo é o plano inicial.

## Épico 1 — Piloto Brasileirão A (primeira carga)
- [ ] Instalar ambiente (venv, `pip install -e ".[dev]"`, `pytest`) no PC de casa
- [ ] `ingest BRA_A --seasons 2025` e revisar `status`
- [ ] `ingest BRA_A` completo (2016–2026)
- [ ] `players` e `managers` para os atletas/técnicos do piloto
- [ ] `odds BRA_A` e completar `config/team_aliases.csv`
- [ ] Rodar `model BRA_A` e registrar resultado vs. odds de fechamento

## Épico 2 — Validação da coleta
- [ ] Conferir `TRANSFER_TYPE` (empréstimo) com 2–3 atletas emprestados conhecidos
- [ ] Conferir `ABSENCE_REASON` (lesão × suspensão) com jogos conhecidos
- [ ] Medir completude por temporada (estatística de time/atleta 2016–2018)
- [ ] Conferir títulos derivados (`pergunta titulos`) contra a lista real de campeões
- [ ] Calibrar limiares do perfil tático (`style.sql`) com times de estilo conhecido

## Épico 3 — Transfermarkt
- [ ] Carga histórica via Kaggle `davidcariboo/player-scores`
- [ ] Scraper para valor de mercado, empresário, data de chegada, contrato
- [ ] Histórico de lesões e jogos perdidos
- [ ] Empréstimos com data de término e opção de compra
- [ ] Títulos históricos de clubes e atletas
- [ ] Casamento de IDs Sofascore ↔ Transfermarkt (atletas e times)

## Épico 4 — Perfil tático e perguntas
- [ ] Estatísticas por tempo (1º/2º) para remover viés de placar
- [ ] Estilo do adversário pré-jogo como feature do modelo
- [ ] Perfil tático do técnico por clube e por fase da carreira
- [ ] Novas perguntas: desempenho após saída do técnico, vs. formação adversária, por estado do placar
- [ ] Peso dos atletas (oGol/zerozero ou base EA FC)

## Épico 5 — Modelo de previsão
- [ ] Modelo de gols (Poisson / Dixon-Coles) para placar exato e over/under
- [ ] Features de desfalques (lesionados/suspensos importantes)
- [ ] Features de cansaço (jogos em 7/14 dias, viagens)
- [ ] Calibração e comparação contínua com odds de fechamento
- [ ] Previsão de jogos futuros (próxima rodada)

## Épico 6 — Site
- [ ] Protótipo Streamlit lendo o DuckDB
- [ ] Página de atleta (dados pessoais, jogo, empréstimo, conquistas)
- [ ] Página de time (estatísticas, perfil tático, elenco, financeiro)
- [ ] Página de técnico (perfil tático entre clubes)
- [ ] "Pergunte aos dados" (vs-estilo, estilos-que-funcionam)
- [ ] Página de previsões da rodada

## Épico 7 — Expansão de competições
- [ ] Preencher IDs Sofascore faltantes (`discover`) no YAML
- [ ] Brasil: Série B e Estaduais (SP, RJ, MG, RS, PR, BA, CE, PE)
- [ ] Continentais: Libertadores, Sul-Americana, Champions, Europa League, Conference, Champions Asiática
- [ ] Américas: ARG, COL, URU, ECU, CHI, MLS
- [ ] Europa: ENG A/B, ESP A/B, ITA A/B, GER A/B, FRA A/B, POR, NED, BEL, RUS
- [ ] Oriente Médio: Arábia Saudita, Qatar, Emirados

## Épico 8 — Financeiro
- [ ] Modelo de carga de balanços (PDF → `club_finance`) com pdfplumber
- [ ] Balanços dos clubes da Série A (último exercício)
- [ ] Transfer bans ativos/futuros (FIFA Registration Bans)
- [ ] Contratos vencendo e maiores ativos por clube
