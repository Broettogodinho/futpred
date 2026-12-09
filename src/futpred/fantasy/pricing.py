"""Preço do atleta no jogo, derivado da projeção (não só da última rodada)."""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_PRICE, MAX_PRICE = 2.0, 20.0
PRICE_PER_POINT = 0.85   # créditos por ponto projetado (calibrar: time médio ≈ orçamento)
BASE = 2.0
SPEED = 0.5              # fração do caminho até o preço-alvo andada por rodada
W_PROJ = 0.6             # peso da projeção no alvo (resto = pontos reais da rodada)


def target_price(points) -> np.ndarray:
    return np.clip(BASE + PRICE_PER_POINT * np.asarray(points, float), MIN_PRICE, MAX_PRICE)


def initial_prices(projection: pd.DataFrame) -> pd.Series:
    """Preço de abertura: média das projeções do atleta (se tiver mais de um jogo)."""
    p = projection.groupby("player_id").projecao.mean()
    return pd.Series(np.round(target_price(p), 2), index=p.index, name="preco")


def update_prices(prices: pd.Series, next_projection: pd.Series, round_points: pd.Series) -> pd.Series:
    """Novo preço após a rodada: anda SPEED em direção ao alvo (projeção + pontos reais)."""
    idx = prices.index
    proj = next_projection.reindex(idx).fillna(0)
    real = round_points.reindex(idx).fillna(0)
    target = target_price(W_PROJ * proj + (1 - W_PROJ) * real)
    new = prices + SPEED * (target - prices)
    return pd.Series(np.round(np.clip(new, MIN_PRICE, MAX_PRICE), 2), index=idx, name="preco")
