# futpred — base de dados de futebol + previsão de jogos

Projeto pessoal. Python local + DuckDB. Piloto: **Brasileirão Série A 2016–2026**.

## Instalação

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q                                              # 36 testes, sem internet
```

## Dois sites: privado e público

| | Site privado (`app/streamlit_app.py`) | Site público (`app/public_app.py`) |
|---|---|---|
| Lê | base completa `data/futpred.duckdb` | **só** o export `data/publico.duckdb` |
| Mostra | tudo, inclusive dado bruto | apenas análise derivada |
| Uso | pesquisa no seu PC | portfólio |

### Governança: o que é público

`python -m futpred.export` gera `data/publico.duckdb` só com análises: classificação e campeões,
perfil tático em percentis, curva de pontos, perfil de técnico, respostas às perguntas
(aproveitamento por estilo), percentis de atleta por 90 min (mínimo de 450 min, por posição) e
previsões do modelo. **Não entram:** estatísticas jogo a jogo, contagens por atleta, escalações,
transferências, valor de mercado, respostas cruas da fonte.

O teste `tests/test_public.py` falha se qualquer coluna de dado bruto aparecer no export, ou se o
site público tentar ler a base privada.

```bash
python -m futpred.export                                   # base real -> data/publico.duckdb
streamlit run app/public_app.py

# com a base demo
python -m futpred.demo
python -m futpred.export --src data/demo.duckdb --out data/publico_demo.duckdb
FUTPRED_PUBLIC_DB=data/publico_demo.duckdb streamlit run app/public_app.py
```

### Site privado

```bash
python -m futpred.demo                                          # base fictícia (4 s)
FUTPRED_DB=data/demo.duckdb streamlit run app/streamlit_app.py  # Windows: set FUTPRED_DB=data\demo.duckdb
streamlit run app/streamlit_app.py                              # base real (data/futpred.duckdb)
```

Páginas: **Visão geral** (classificação, completude, campeões) · **Time** (indicadores, perfil tático com radar, pontos acumulados, elenco, emprestados) · **Atleta** (dados pessoais, temporadas, jogos perdidos, transferências) · **Técnico** (perfil entre clubes) · **Pergunte aos dados** (vs. estilo do adversário, estilos que funcionam, reação ao placar).
Feche a coleta antes de abrir o site: o DuckDB não deixa ler enquanto outro processo escreve.

## Uso (ordem do piloto)

```bash
# 1. jogos, estatísticas de time/atleta, escalações, formações, técnicos (Sofascore)
python -m futpred.pipeline ingest BRA_A --seasons 2025    # teste com 1 temporada
python -m futpred.pipeline ingest BRA_A                   # 2016 em diante
python -m futpred.pipeline status                         # % de jogos com estatística

# 2. perfil dos atletas (contrato, valor, posições, histórico/empréstimos) e técnicos
python -m futpred.pipeline players --competition BRA_A --since 2025-01-01
python -m futpred.pipeline managers

# 3. odds de fechamento (benchmark) + modelo
python -m futpred.pipeline odds BRA_A
python -m futpred.pipeline model BRA_A --test-seasons 2

# 4. perguntas
python -m futpred.pipeline pergunta vs-estilo --time Corinthians --mando casa --competicao BRA_A
python -m futpred.pipeline pergunta estilos-que-funcionam --time Corinthians --mando fora --competicao BRA_A
#   (estilo do 1º tempo por padrão; --periodo jogo para o jogo todo)
python -m futpred.pipeline pergunta perfil-time --time Corinthians
python -m futpred.pipeline pergunta perfil-tecnico --tecnico "Dorival"
python -m futpred.pipeline pergunta emprestados --time Corinthians
python -m futpred.pipeline pergunta titulos --time Corinthians
```

Tempo estimado: ~380 jogos/temporada × 5 requisições × ~2,5 s ≈ **80 min por temporada**.
Tudo fica em cache (`bronze.raw_payload`): se cair no meio, rode de novo e ele continua.
O banco abre direto no Power BI/DBeaver (`data/futpred.duckdb`) ou com `duckdb` no Python.

## Arquitetura

```
Sofascore / football-data / (Transfermarkt)
        │  JSON/CSV cru
        ▼
bronze.raw_payload ──► silver.* (normalizado, independe da fonte) ──► gold.* (views)
                                                                    │
                       model.py (features pré-jogo + backtest) ◄────┤
                       analysis.py (perguntas)                ◄─────┘
```

| Camada | Tabelas principais |
|---|---|
| silver | `match`, `team_match_stats`, `player_match_stats`, `match_absence`, `player`, `player_snapshot`, `player_transfer`, `manager`, `match_odds`, `club_finance`, `transfer_ban`, `trophy` |
| gold | `player_season`, `player_absences`, `team_season`, `team_match_style`, `team_season_style`, `coach_profile`, `player_loan_status`, `titles`, `backtest_predictions` |

## Perfil tático (modelo "tática EA FC")

Mesmo modelo para **time no jogo**, **time na temporada** e **técnico** (média dos times que comandou, em todos os clubes). Cada dimensão é classificada pelo percentil dentro da mesma competição + temporada:

| Dimensão | Rótulos | Base do cálculo |
|---|---|---|
| Formação | 4-3-3, 5-4-1... | escalação do Sofascore |
| Construção | Passe curto · Equilibrado · Bola longa · Contra-ataque | posse, volume de passes, % bola longa |
| Defesa | Agressivo · Alto · Equilibrado · Bloco baixo | PPDA aproximado |
| Largura | Por dentro · Misto · Pelos lados | cruzamentos |
| **Fechado** | sim/não | bloco baixo + posse < 47% na temporada |

Limiares estão em `src/futpred/style.sql` — ajuste à vontade.

**Viés de placar:** quem sai na frente recua e cede posse, então o estilo do jogo todo é contaminado pelo resultado. Por isso `estilos-que-funcionam` usa o estilo do **1º tempo** por padrão, e `estilo_por_placar` mostra como o time muda no 2º tempo conforme o placar do intervalo. Ainda é associação, não causa.

## De onde vem cada campo pedido

✅ coletado · 🟡 parcial/aproximado · ⏳ fase futura

**1. Dados pessoais**

| Campo | Fonte | Status |
|---|---|---|
| Nome, data nasc. (idade), altura, pé | Sofascore `/player` | ✅ |
| Peso | nenhuma das fontes grandes publica | ⏳ oGol/zerozero ou base EA FC |
| Clube atual, contrato até, valor de mercado | Sofascore (valor = estimativa Sofascore) | ✅ / 🟡 trocar por Transfermarkt |
| Função principal / secundária | Sofascore `positionsDetailed` | 🟡 Transfermarkt é melhor |
| **Emprestado / clube dono** | Sofascore `/transfer-history` | 🟡 conferir códigos de tipo (abaixo) |
| Data de chegada | último registro de transferência | ✅ |
| Empresário | só Transfermarkt | ⏳ |
| Conquistas | derivadas dos jogos (`gold.titles`) | 🟡 só competições coletadas |

**2. Dados de jogo do atleta** — todos ✅ via escalação do Sofascore: jogos, titular/reserva, minutos, passes certos/errados, chutes certos/errados (fora + bloqueados), dribles, desarmes, recuperações, interceptações, faltas cometidas/sofridas, amarelos/vermelhos, assistências, passes-chave, erros defensivos (que geraram chute/gol), nota.
Lesões / jogos perdidos: 🟡 `match_absence` (ausências por jogo); histórico de lesões completo ⏳ Transfermarkt.

**3. Dados de times** — ✅ todos em `gold.team_season`: jogos (liga/mata-mata/casa/fora), gols (casa/fora, marcados/sofridos), faltas, chutes e chutes a gol (a favor/concedidos), chances claras (a favor/concedidas), impedimentos (cometidos/provocados), escanteios e pênaltis (a favor/contra), estilo e modelo de jogo (seção acima).

**3.1 Financeiro** — ⏳ fase 3: tabelas `club_finance` e `transfer_ban` prontas, carga a partir dos PDFs de balanço e da lista de bans da FIFA.

## Coisas para conferir na primeira carga real

Escrevi o coletor a partir do formato conhecido da API do Sofascore, mas ela não é documentada. Depois de rodar 1 temporada:

1. `TRANSFER_TYPE` em `parse_sofascore.py` — confira com 2–3 atletas que você sabe que estão emprestados.
2. `ABSENCE_REASON` — confira com um jogo onde você sabe quem estava lesionado e quem estava suspenso.
3. `pipeline status` — temporadas antigas (2016–2018) devem ter menos estatística de atleta.
4. `odds BRA_A` vai listar nomes de times sem correspondência → adicione em `config/team_aliases.csv`.
5. IDs de liga marcados `conferir`/`null` em `config/competitions.yaml` → `pipeline discover "Mineiro"`.

## Fantasy futpred

Fantasy game do Brasileirão baseado nas análises (o Cartola FC foi encerrado pela Globo em
09/12/2026). Regras, arquitetura e cronograma em [`docs/FANTASY.md`](docs/FANTASY.md).
O motor (`src/futpred/fantasy/`) já pontua, projeta e precifica:

```bash
python -m futpred.pipeline fantasy pontuar  --temporada 2025 --rodada 10   # pontos por scout
python -m futpred.pipeline fantasy projetar --temporada 2025 --rodada 11   # projeção explicada + técnicos
python -m futpred.pipeline fantasy backtest --temporada 2025               # projeção × pontos reais
```

## Modelo

`model.py`: Elo (com regressão à média entre temporadas) + forma recente (médias móveis de 5 e 10 jogos, só com jogos anteriores) → regressão logística multinomial (vitória/empate/derrota). Backtest treina com temporadas anteriores e testa nas últimas, comparando com: frequência histórica, só Elo, e **odds de fechamento** (o adversário a bater).

## Próximos passos

1. Rodar o piloto e ajustar os pontos acima.
2. Transfermarkt (Kaggle `davidcariboo/player-scores` + scraping) para valor, empresário, lesões, títulos históricos.
3. Estilo do adversário como feature do modelo.
4. Página de previsões no site.
5. Publicar o site público: repositório público só com `app/public_app.py`, `app/public_views.py`
   e o `publico.duckdb`, hospedado no Streamlit Community Cloud; atualização diária via GitHub Actions.
5. Expandir ligas (Série B, Libertadores, Estaduais...) — basta `enabled`/`ingest`.

> Uso pessoal: a API do Sofascore não é oficial e os termos de uso dela não permitem coleta automatizada. Se o site ficar público, troque a fonte por uma API licenciada (API-Football, Sportmonks, Opta).
