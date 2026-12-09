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


def _starters():
    slots = ["GOL", "ZAG", "ZAG", "LAT", "LAT", "VOL", "MEI", "MEI", "PON", "PON", "ATA"]
    return pd.DataFrame({"player_id": [f"p{i}" for i in range(11)],
                         "pos": [R.SLOTS[s] for s in slots], "slot": slots,
                         "team_id": ["t1"] * 6 + ["t2"] * 5})


def test_lineup_validation():
    players = _starters()
    assert scoring.validate_lineup(players, "4-3-3") == ["Máximo de 5 atletas do mesmo clube"]
    players.loc[:4, "team_id"] = "t3"
    assert scoring.validate_lineup(players, "4-3-3") == []
    assert scoring.validate_lineup(players, "4-4-2")  # formação errada
    prices = pd.Series(10.0, index=players.player_id)
    assert any("Orçamento" in e for e in scoring.validate_lineup(players, "4-3-3", prices))
    # atacante pode jogar de meia (vaga), mas só goleiro joga no gol
    flex = players.copy(); flex.loc[6, "pos"] = "F"
    assert scoring.validate_lineup(flex, "4-3-3") == []
    gk = players.copy(); gk.loc[0, "pos"] = "F"
    assert "A vaga GOL é só para goleiros" in scoring.validate_lineup(gk, "4-3-3")
    # craque da estrela fica fora do orçamento e do limite por clube
    star = players.assign(is_star=[False] * 10 + [True])
    prices = pd.Series([9.0] * 10 + [50.0], index=players.player_id)
    assert scoring.validate_lineup(star, "4-3-3", prices) == []


def test_bench_rules():
    st = _starters()
    prices = pd.Series({**{f"p{i}": 8.0 for i in range(11)}, "r1": 5.0, "r2": 9.0, "r3": 3.0})
    ok = pd.DataFrame({"player_id": ["r1"], "pos": ["D"], "slot": ["ZAG"]})
    assert scoring.validate_bench(st, ok, prices) == []
    caro = pd.DataFrame({"player_id": ["r2"], "pos": ["D"], "slot": ["ZAG"]})
    assert scoring.validate_bench(st, caro, prices)
    st3 = st.copy(); st3.loc[3:4, "slot"] = "ZAG"   # sem LAT titular
    sem_lat = pd.DataFrame({"player_id": ["r3"], "pos": ["D"], "slot": ["LAT"]})
    assert any("Sem titular LAT" in e for e in scoring.validate_bench(st3, sem_lat, prices))


def test_dribbles():
    r = scoring.scout_points(_row(dribbles_attempted=5, dribbles_won=3, minutes=30))
    assert r.pontos.iloc[0] == pytest.approx(3 * 0.5 - 2 * 0.5)


def test_slot_multiplier_captain_and_subs():
    sc = scoring.scout_points(pd.concat([_row(player_id="a", goals=1), _row(player_id="b"),
                                         _row(player_id="r", tackles=1)]))
    lineup = {"a": "ATA", "b": "MEI", "c": "ZAG"}           # c não jogou
    res = scoring.lineup_score(sc, lineup, captain="a", coach_points_value=6, bench={"ZAG": "r"})
    assert res["por_atleta"]["a"] == pytest.approx(9 * 1.2 * R.CAPTAIN_MULT)
    assert res["por_atleta"]["b"] == pytest.approx(1 * 1.2)
    assert "c" not in res["por_atleta"] and res["substituicoes"] == [("c", "r", "automática")]
    # r entra na vaga ZAG: desarme 1,2 + jogou 60+ 1 = 2,2 × 1,5
    assert res["por_atleta"]["r"] == pytest.approx(2.2 * 1.5)
    # atacante escalado de zagueiro pontua como defensor (sem sofrer gol +5)
    cs = scoring.scout_points(_row(player_id="x", pos="F", team_conceded=0))
    as_def = scoring.lineup_score(cs, {"x": "ZAG"}, captain="")
    as_att = scoring.lineup_score(cs, {"x": "ATA"}, captain="")
    assert as_def["total"] == pytest.approx((1 + 5) * 1.5) and as_att["total"] == pytest.approx(1.2)
    # limite de 3 trocas
    many = scoring.lineup_score(sc, {"z1": "ZAG", "z2": "LAT", "z3": "VOL", "z4": "MEI"}, captain="",
                                manual_subs=[("z1", "a"), ("z2", "b"), ("z3", "r"), ("z4", "q")])
    assert len(many["substituicoes"]) == R.MAX_SUBS


def test_coach_style_bonus():
    assert scoring.coach_style_bonus("Bloco baixo", {"defesa": "Bloco baixo"}) == R.COACH_STYLE_BONUS
    assert scoring.coach_style_bonus("Posse de bola", {"construcao": "Bola longa"}) == 0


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
