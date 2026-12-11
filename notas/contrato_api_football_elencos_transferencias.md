# Adendo ao contrato do coletor API-Football: elencos e transferências

Leitor: Antigravity. Complementa `notas/contrato_coletor_api_football.md`, e todas as regras de lá continuam valendo: cache no bronze, nada de contas novas, sem scraping, parar em 95 req/dia, commit com autor Bruno, `pytest -q` antes de salvar.

## Por quê
O dataset do Transfermarkt parou em 06/07/2026. O valor futpred (`src/futpred/valuation.py`) precisa saber em que clube cada atleta está hoje e quando ele chegou. Elencos e transferências da API-Football resolvem isso dentro da licença.

## O que coletar
| Endpoint | Chamadas | Para quê |
|---|---|---|
| `/players/squads?team={id}` | 1 por time (20 por temporada) | elenco atual: atleta, número, posição, idade |
| `/transfers?team={id}` | 1 por time | histórico de transferências, com tipo (`Loan`, `Free`, `N/A`, valor) |

Total: cerca de 40 chamadas para a Série A. Na cota Free, faça num dia em que sobrar cota da carga de jogos. A carga de 2024→2023→2022 continua sendo a prioridade.

Use os ids de time de `silver.team_xref` (`source='api-football'`) e salve cada resposta em `bronze.raw_payload` (`source='api-football'`).

## Para onde vai (silver)
- **`silver.player_transfer`**, com `source='api-football'`:
  - `player_id` no mesmo formato de id já usado pelo coletor (`apif:<id>`);
  - `transfer_date`;
  - `from_team_id` e `to_team_id` pelo `team_xref` quando o time for conhecido; senão `'apif:<id do time>'`;
  - nomes dos times;
  - `transfer_type`:
    - `Loan` → `'loan'`;
    - volta de empréstimo, quando a API indicar → `'loan_return'`;
    - `Free` → `'free'`;
    - com valor → `'transfer'`;
    - demais → `'other'`;
  - `fee_eur` só se a API trouxer valor numérico em euro; senão NULL.
- **`silver.player_snapshot`**, com `source='api-football'`: uma linha por atleta do elenco, com `snapshot_date` igual à data da coleta e `team_id`. Valor, contrato e empresário ficam NULL, porque a API não tem.
- **`silver.player`**: inserir quem ainda não existe (nome, idade → `birth_date` se vier, posição). Não sobrescrever atletas `tm:`.

## Não fazer
- Não casar atletas entre fontes (`tm:` × `apif:`). Isso é o KAN-25 e fica comigo, por nome + nascimento + clube.
- Não mexer em `valuation.py`, `transfermarkt.py`, `gold.py`, `export.py` nem `web/`.

## Testes
- Fixture JSON pequena para cada endpoint em `tests/fixtures/`.
- Testar: mapeamento do tipo de transferência, idempotência (rodar 2× não duplica) e time desconhecido virando `'apif:<id>'`.
