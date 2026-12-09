# Fantasy futpred — design

> Contexto: a Globo anunciou em 09/12/2026 o fim do Cartola FC (não terá edição em 2027).
> Objetivo: um fantasy game do Brasileirão **baseado nas análises do futpred**.
> Escopo decidido: começar com amigos e abrir depois · **sem dinheiro** (só pontos e ranking) ·
> MVP jogável na **rodada 1 do Brasileirão 2027 (27/01/2027)**.

Nome provisório: **futpred Fantasy**. Nada de marcas, escudos ou nomes de produtos de terceiros
(nem "Cartola", nem "cartoletas").

## 1. O que diferencia

| Fantasy tradicional | futpred Fantasy |
|---|---|
| Preço sobe/desce pela pontuação da rodada | Preço = **projeção de pontos do modelo** (forma, minutos esperados, adversário, mando) |
| Dica = "média de pontos" | **Projeção por rodada** explicada: "contra time fechado, fora, esse meia rende X" |
| Escalação = 11 nomes + técnico | + **Estilo tático** (modelo EA FC): bônus quando os jogadores reais executam o estilo escolhido |

## 2. Regras (v1)

### Elenco
- 11 jogadores + 1 técnico, orçamento inicial **100 créditos**.
- Posições: Goleiro, Defensor, Meio-campista, Atacante.
- Formações: 3-4-3, 3-5-2, 4-3-3, 4-4-2, 4-5-1, 5-3-2, 5-4-1.
- Máximo de **5 jogadores do mesmo clube**.
- **Capitão**: pontuação ×1,5.
- Mercado fecha no início do 1º jogo da rodada e reabre após o processamento.

### Scouts (pontuação por jogo)
Definidos em `src/futpred/fantasy/rules.py` (fonte única da verdade).

| Scout | Pontos |
|---|---|
| Gol | +8,0 |
| Assistência | +5,0 |
| Chute no alvo | +1,2 |
| Chute para fora / bloqueado | +0,5 |
| Passe-chave | +1,0 |
| Passe certo | +0,03 |
| Drible certo | +0,6 |
| Desarme | +1,2 |
| Interceptação | +1,0 |
| Recuperação de bola | +0,3 |
| Falta sofrida | +0,5 |
| Falta cometida | −0,5 |
| Cartão amarelo / vermelho | −2,0 / −5,0 |
| Erro que gerou chute / gol | −2,0 / −5,0 |
| Jogou 60+ minutos | +1,0 |
| Sem sofrer gol (60+ min) | Goleiro +5 · Defensor +5 · Meio +1 |
| Defesa (goleiro) | +1,3 |
| Gol sofrido (goleiro) | −1,0 |

**Técnico**: vitória +6, empate +2, derrota 0, mais 0,5 × saldo de gols (limitado a ±3).

### Estilo tático (escolha 1 por rodada)
| Estilo | Bônus |
|---|---|
| Pressão alta | desarmes, interceptações e recuperações ×1,25 |
| Posse de bola | passes certos e passes-chave ×1,25 |
| Contra-ataque | gols e assistências ×1,20 **se o time real do jogador teve < 45% de posse** |
| Bloco baixo | "sem sofrer gol" e defesas ×1,5 |

O "Contra-ataque" usa a análise do futpred na própria regra: o bônus só vale se o time
realmente jogou daquele jeito.

## 3. Como as análises entram

1. **Projeção de pontos** (`fantasy/projection.py`): taxa de cada scout por 90 min do jogador,
   puxada para a média da posição quando há poucos minutos (shrinkage) × minutos esperados ×
   fator de adversário (pontos da posição contra o perfil defensivo do adversário, aprendido do
   histórico) × probabilidade de não sofrer gol.
2. **Preço** (`fantasy/pricing.py`): preço inicial pela projeção; após cada rodada o preço anda
   uma fração em direção ao novo preço-alvo (projeção + desempenho real).
3. **Dicas**: projeções expostas no app com a explicação (adversário, mando, estilo).

## 4. Arquitetura

```
API licenciada (API-Football) ──► coleta pós-rodada ──► motor (Python: scouts, projeção, preço)
                                                              │
                         Postgres (Supabase: auth + dados do jogo)  ◄──┘
                                   │
                        App (MVP: Streamlit + login) ── depois: front web próprio
```

- **Fonte dos dados do jogo: API licenciada**, porque a pontuação por jogador é praticamente
  dado bruto e é exibida a todos os participantes. O Sofascore segue só como base privada de pesquisa.
- **Motor em Python puro** (sem dependência de front): reaproveitado quando o app crescer.
- **Supabase** (Postgres + autenticação + regras de acesso por linha): usuários, times, escalações,
  ligas, rodadas, preços e pontos. Pensado para abrir ao público depois sem migrar o banco.
- **MVP em Streamlit** com login; para abrir ao público, trocar o front mantendo motor e banco.

## 5. Cronograma até 27/01/2027

| Semana | Entrega |
|---|---|
| 09–13/12 | Design + motor (pontuação, projeção, preço) com testes ✅ |
| 14–20/12 | Coletor API-Football (elencos, jogos, estatísticas por jogador) + carga 2025–2026 para calibrar |
| 21–27/12 | Calibração: pesos dos scouts, preços iniciais, validação das projeções (backtest) |
| 28/12–03/01 | Banco do jogo no Supabase + login |
| 04–10/01 | App: mercado, escalação, estilo, capitão, regras de orçamento/clube |
| 11–17/01 | Ligas entre amigos, ranking geral e por rodada, processamento da rodada |
| 18–24/01 | Rodada de teste com amigos (simulando jogos de 2026), correções |
| 27/01 | **Rodada 1** |

Riscos: tabela oficial de 2027 ainda não publicada; atrasos de dados da API no pós-jogo;
regras precisam de calibração para não premiar um único tipo de jogador.
