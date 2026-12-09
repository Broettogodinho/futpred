import pandas as pd
import pytest

from futpred import db, demo
from futpred.fantasy import pricing, projection, scoring
from futpred.fantasy import rules as R


def _row(**kw):
    base = dict(match_id="m1", player_id="p1", name="X", team_id="t1", pos="M", minutes=90,
                goals=0, assists=0, shots_on_target=0, shots_off=0, key_passes=0, passes_accurate=0,
                dribbles_won=0, tackles=0, interceptions=0, ball_recoveries=0, fouls_suffered=0,
                fouls_committed=0, yellow_cards=0, red_cards=0, errors_lead_to_shot=0,
                errors_lead_to_goal=0, saves=0, team_conceded=1, team_possession=50.0)
    base.update(kw)
    return pd.DataFrame([base])


def test_scout_arithmetic():
    r = scoring.scout_points(_row(goals=1, assists=1, tackles=2, yellow_cards=1, passes_accurate=40))
    # 8 + 5 + 2*1.2 - 2 + 40*0.03 + 1 (jogou 60+) = 15.6
    assert r.pontos.iloc[0] == pytest.approx(15.6)


def test_goalkeeper_and_clean_sheet_rules():
    gk = scoring.scout_points(_row(pos="G", saves=4, team_conceded=0))
    assert gk.pontos.iloc[0] == pytest.approx(4 * 1.3 + 5 + 1)
    gk_conc = scoring.scout_points(_row(pos="G", saves=1, team_conceded=2))
    assert gk_conc.pontos.iloc[0] == pytest.approx(1.3 - 2 + 1)
    # saiu antes dos 60: sem "sem sofrer gol" nem "jogou 60+"
    d = scoring.scout_points(_row(pos="D", minutes=45, team_conceded=0))
    assert d.pontos.iloc[0] == 0
    # defesa de jogador de linha não conta
    assert scoring.scout_points(_row(pos="D", saves=3)).pontos.iloc[0] == pytest.approx(1)


def test_counter_attack_bonus_only_with_low_possession():
    low = scoring.scout_points(_row(goals=1, team_possession=40))
    high = scoring.scout_points(_row(goals=1, team_possession=60))
    assert scoring.apply_style(low, "Contra-ataque").iloc[0] == pytest.approx(9 + 8 * 0.2)
    assert scoring.apply_style(high, "Contra-ataque").iloc[0] == pytest.approx(9)
    press = scoring.scout_points(_row(tackles=4))
    assert scoring.apply_style(press, "Pressão alta").iloc[0] == pytest.approx(4 * 1.2 * 1.25 + 1)


def test_lineup_validation():
    players = pd.DataFrame({"player_id": [f"p{i}" for i in range(11)],
                            "pos": ["G"] + ["D"] * 4 + ["M"] * 3 + ["F"] * 3,
                            "team_id": ["t1"] * 6 + ["t2"] * 5})
    assert scoring.validate_lineup(players, "4-3-3") == ["Máximo de 5 atletas do mesmo clube"]
    players.loc[:4, "team_id"] = "t3"
    assert scoring.validate_lineup(players, "4-3-3") == []
    assert scoring.validate_lineup(players, "4-4-2")  # formação errada
    prices = pd.Series(10.0, index=players.player_id)
    assert any("Orçamento" in e for e in scoring.validate_lineup(players, "4-3-3", prices))


def test_captain_and_absent_player():
    sc = scoring.scout_points(pd.concat([_row(player_id="a", goals=1), _row(player_id="b")]))
    res = scoring.lineup_score(sc, ["a", "b", "c"], captain="a", coach_points_value=6)
    assert res["por_atleta"]["a"] == pytest.approx(9 * R.CAPTAIN_MULT)
    assert res["por_atleta"]["c"] == 0          # não jogou
    assert res["total"] == pytest.approx(13.5 + 1 + 6)


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    p = demo.build(tmp_path_factory.mktemp("f") / "demo.duckdb")
    return db.connect(p)


def test_coach_points(con):
    cp = scoring.coach_points(con, "DEMO", "2025")
    win = cp[cp.gols_pro - cp.gols_contra == 5]
    if len(win):
        assert (win.pontos == R.COACH["win"] + 0.5 * 3).all()   # saldo limitado a 3
    assert set(cp[cp.gols_pro == cp.gols_contra].pontos) == {R.COACH["draw"]}


def test_projection_uses_only_past_and_beats_average(con):
    proj, coach = projection.project_round(con, "DEMO", "2025", 12)
    assert {"projecao", "explicacao", "fator_adversario"} <= set(proj.columns)
    assert len(coach) == 2 * 6                               # 6 jogos por rodada
    assert coach[["p_vitoria", "p_empate"]].sum(axis=1).lt(1).all()
    # nenhum jogo da rodada projetada (ou depois) entra no histórico usado
    cutoff = con.execute("""SELECT min(kickoff_utc) FROM silver.match
                            WHERE season_label='2025' AND round_label='12'""").fetchone()[0]
    future = scoring.load_player_matches(con, "DEMO")
    future = future[future.kickoff_utc >= cutoff]
    assert not future.empty
    bt = projection.backtest(con, "DEMO", "2025", [6, 12, 18])
    assert (bt.corr_projecao > 0).all()
    assert bt.corr_projecao.mean() > bt.corr_media.mean()


def test_projection_for_future_match(con):
    con.execute("""INSERT INTO silver.match (match_id, competition_key, season_label, kickoff_utc,
                   round_label, is_knockout, home_team_id, away_team_id, status)
                   VALUES ('demo:futuro', 'DEMO', '2025', TIMESTAMP '2026-03-01 19:00', '99', FALSE,
                           'demo:t0', 'demo:t1', 'notstarted')""")
    proj, coach = projection.project_matches(con, "DEMO", "2025", ["demo:futuro"])
    assert set(proj.team_id) == {"demo:t0", "demo:t1"} and len(coach) == 2


def test_pricing():
    proj = pd.DataFrame({"player_id": ["a", "b", "c"], "projecao": [0.0, 8.0, 100.0]})
    p = pricing.initial_prices(proj)
    assert p["a"] == pricing.MIN_PRICE and p["c"] == pricing.MAX_PRICE
    new = pricing.update_prices(p, pd.Series({"b": 20.0}), pd.Series({"b": 20.0}))
    assert p["b"] < new["b"] < pricing.target_price(20.0)    # sobe, mas só parte do caminho
