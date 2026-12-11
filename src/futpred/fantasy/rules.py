"""Regras do futpred Fantasy (fonte única da verdade; ver docs/FANTASY.md)."""
from __future__ import annotations

# scout -> (coluna em silver.player_match_stats ou derivada, pontos por ocorrência)
SCOUTS: dict[str, tuple[str, float]] = {
    "Gol":                    ("goals", 8.0),
    "Assistência":            ("assists", 5.0),
    "Chute no alvo":          ("shots_on_target", 1.2),
    "Chute fora/bloqueado":   ("shots_off", 0.5),
    "Passe-chave":            ("key_passes", 1.0),
    "Passe certo":            ("passes_accurate", 0.03),
    "Drible certo":           ("dribbles_won", 0.5),
    "Drible errado":          ("dribbles_lost", -0.5),    # tentativas - certos
    "Desarme":                ("tackles", 1.2),
    "Interceptação":          ("interceptions", 1.0),
    "Recuperação":            ("ball_recoveries", 0.3),
    "Falta sofrida":          ("fouls_suffered", 0.5),
    "Falta cometida":         ("fouls_committed", -0.5),
    "Amarelo":                ("yellow_cards", -2.0),
    "Vermelho":               ("red_cards", -5.0),
    "Erro que gerou chute":   ("errors_lead_to_shot", -2.0),
    "Erro que gerou gol":     ("errors_lead_to_goal", -5.0),
    "Defesa":                 ("saves_gk", 1.3),          # só goleiro
    "Gol sofrido":            ("conceded_gk", -1.0),      # só goleiro, 60+ min
    "Jogou 60+":              ("played_60", 1.0),
    "Sem sofrer gol":         ("clean_sheet", 0.0),       # valor por posição abaixo
}
CLEAN_SHEET = {"G": 5.0, "D": 5.0, "M": 1.0, "F": 0.0}
MIN_MINUTES_CS = 60

# scouts que dependem do contexto do jogo (placar/adversário), não da "taxa" do atleta
CONTEXT_SCOUTS = {"Sem sofrer gol", "Gol sofrido", "Jogou 60+"}

COACH = {"win": 6.0, "draw": 2.0, "loss": 0.0, "per_goal_diff": 0.5, "goal_diff_cap": 3}

CAPTAIN_MULT = 1.5
CURRENCY = "predcoins"
BUDGET = 100.0          # titulares + técnico (reservas e craque da estrela ficam fora)
MAX_PER_CLUB = 5
FORMATIONS = {  # D-M-F (+1 goleiro); D = ZAG+LAT, M = VOL+MEI, F = PON+ATA
    "3-4-3": (3, 4, 3), "3-5-2": (3, 5, 2), "4-3-3": (4, 3, 3), "4-4-2": (4, 4, 2),
    "4-5-1": (4, 5, 1), "5-3-2": (5, 3, 2), "5-4-1": (5, 4, 1),
}

# Estilo tático: scouts multiplicados (condição opcional avaliada por jogador/jogo)
STYLES: dict[str, dict] = {
    "Pressão alta":  {"mult": 1.25, "scouts": ["Desarme", "Interceptação", "Recuperação"]},
    "Posse de bola": {"mult": 1.25, "scouts": ["Passe certo", "Passe-chave"]},
    "Contra-ataque": {"mult": 1.20, "scouts": ["Gol", "Assistência"],
                      "condition": "team_possession < 45"},
    "Bloco baixo":   {"mult": 1.50, "scouts": ["Sem sofrer gol", "Defesa"]},
}
# Grupos de posição: usados na tabela "Por posição" (sem sofrer gol, defesa, gol sofrido),
# nas formações e na projeção.
POSITIONS = {"G": "Goleiro", "D": "Defensor", "M": "Meio-campista", "F": "Atacante"}

# As 7 posições de escalação (vagas). O atleta pontua pela vaga em que foi escalado;
# a vaga GOL é só para goleiros.
SLOTS = {"GOL": "G", "LAT": "D", "ZAG": "D", "VOL": "M", "MEI": "M", "PON": "F", "ATA": "F"}
# Multiplicador final por vaga (aplicado após o estilo e antes do capitão). Valores iniciais,
# a calibrar com dados reais para que as vagas tenham média parecida.
SLOT_MULT = {"GOL": 2.0, "LAT": 1.5, "ZAG": 1.5, "VOL": 1.2, "MEI": 1.2, "PON": 1.2, "ATA": 1.2}

# Banco: até 1 reserva por vaga presente entre os titulares; fora do orçamento, mas mais
# barato que o titular mais barato da mesma vaga. Até 3 substituições por rodada
# (automáticas incluídas).
MAX_SUBS = 3

# Técnico: bônus quando o time real joga no estilo escolhido (classificação do futpred).
COACH_STYLE_BONUS = 2.0
STYLE_MATCH = {  # estilo do fantasy -> (coluna em silver.team_match_style, rótulos que contam)
    "Pressão alta":  ("defesa", {"Agressivo", "Alto"}),
    "Posse de bola": ("construcao", {"Passe curto"}),
    "Contra-ataque": ("construcao", {"Contra-ataque"}),
    "Bloco baixo":   ("defesa", {"Bloco baixo"}),
}

# Estrela: 1 por participante no início (vale para todas as competições dele), +1 por
# competição vencida (ligas entre amigos só com 20+ times). Cada time tem no máximo 1 craque,
# sempre titular, fora do orçamento e do limite por clube; trocável por outro craque, nunca vendido.
STARS_START = 1
MIN_TEAMS_FOR_STAR = 20
MAX_STARS_PER_TEAM = 1

# Ligas entre amigos
LEAGUE_FORMATS = ("pontos corridos", "mata-mata", "copa")
LEAGUE_MIN_TEAMS, LEAGUE_MAX_TEAMS = 8, 64
