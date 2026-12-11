"""Valor futpred: combinação modelo × âncora e variáveis sem olhar o futuro."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from futpred import db, valuation


def test_blend_weights():
    # âncora recente domina; antiga cede para o modelo; sem âncora = modelo
    lv, w = valuation.blend([np.log(10)] * 3, [np.log(20), np.log(20), np.nan], [0, 3000, 0],
                            sigma2_model=0.5, a=0.05, b=0.001)
    assert w[0] > 0.9 and w[1] < 0.2 and w[2] == 0
    assert np.exp(lv[0]) > 18 and np.exp(lv[2]) == pytest.approx(10)


@pytest.fixture()
def con(tmp_path):
    c = db.connect(tmp_path / "v.duckdb")
    c.execute("INSERT INTO silver.team (team_id, name) VALUES ('A','Alfa'),('B','Beta')")
    c.execute("""INSERT INTO silver.player (player_id, name, birth_date, height_cm, position_main)
                 VALUES ('tm:1','Um','2000-01-01',180,'Centre-Forward'),
                        ('tm:2','Dois','1995-01-01',185,'Goalkeeper')""")
    d0 = datetime(2025, 3, 1, 20)
    for i in range(20):
        mid = f"m{i}"
        c.execute("""INSERT INTO silver.match (match_id, competition_key, season_label, kickoff_utc,
                     home_team_id, away_team_id, home_goals, away_goals)
                     VALUES (?, 'BRA_A', '2025', ?, 'A', 'B', 2, 1)""", [mid, d0 + timedelta(days=7 * i)])
        c.execute("INSERT INTO silver.tm_player_match VALUES (?, 'tm:1', 'A', true, 90, 'CF', 1, 0, 0, 0)", [mid])
        c.execute("INSERT INTO silver.tm_player_match VALUES (?, 'tm:2', 'B', true, 90, 'GK', 0, 0, 0, 0)", [mid])
    yield c
    c.close()


def test_features_only_look_back(con):
    pts = pd.DataFrame({"player_id": ["tm:1", "tm:1"], "d": [date(2025, 4, 1), date(2026, 1, 1)],
                        "team_id": ["A", "A"]})
    f = valuation.features(con, pts).sort_values("d")
    first, later = f.iloc[0], f.iloc[1]
    assert first.minutos == 5 * 90 and first.gols == 5       # só os 5 jogos antes de 01/04
    assert later.minutos == 20 * 90 and later.cobertura == 20
    assert later.ppg_clube == 3 and later.posicao == "ATA"
    assert later.pct_minutos == pytest.approx(1.0)
    assert later.gols90 == pytest.approx(1.0)


def test_anchor_decay_grows_with_time(con):
    rows = []
    rng = np.random.default_rng(0)
    for p in range(60):
        lv = np.log(1e6)
        for k in range(8):
            rows.append((f"tm:{100 + p}", date(2018, 1, 1) + timedelta(days=120 * k), "A", int(np.exp(lv))))
            lv += rng.normal(0, 0.3)
    con.executemany("""INSERT INTO silver.player_snapshot (player_id, snapshot_date, source, team_id, market_value_eur)
                       VALUES (?, ?, 'transfermarkt', ?, ?)""", rows)
    a, b = valuation.anchor_decay(con)
    assert b > 0  # quanto mais velho o valor, maior o erro de usá-lo como está
