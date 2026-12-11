import numpy as np
import pytest

from futpred import analysis, db
from futpred import parse_sofascore as P
from futpred.pipeline import ingest_event
from test_pipeline import COMP, FIX, FakeClient


@pytest.fixture
def con():
    return db.connect(":memory:")


def test_formation_manager_transfer(con):
    ingest_event(con, FakeClient(), FIX["event"], COMP, "2024")
    m = con.execute("SELECT home_formation, away_manager_id, winner_code FROM silver.match").fetchone()
    assert m == ("4-3-3", "sofa:795", 1)
    db.upsert(con, "silver.player_transfer", P.parse_transfers(20, FIX["transfers"]))
    loan = con.execute("SELECT emprestado, clube_dono, clube_atual FROM silver.player_loan_status"
                       ).fetchone()
    assert loan == (True, "Palmeiras", "Flamengo")


def _styled_league(con, seed=1):
    """6 times; 'Retranca' e 'Ferrolho' jogam fechados. 'Alvinegro' é o time analisado."""
    rng = np.random.default_rng(seed)
    teams = {1: ("Alvinegro", 0.3, "open"), 2: ("Retranca", 0.0, "closed"),
             3: ("Ferrolho", -0.1, "closed"), 4: ("Tricolor", 0.1, "open"),
             5: ("Verdão", 0.2, "open"), 6: ("Colorado", 0.0, "open")}
    k = 0
    for season in ("2023", "2024"):
        for rep in range(2):
            for h in teams:
                for a in teams:
                    if h == a:
                        continue
                    k += 1
                    ev = {"id": k, "startTimestamp": 1672531200 + k * 86400 * 2,
                          "status": {"type": "finished"}, "roundInfo": {"round": 1},
                          "homeTeam": {"id": h, "name": teams[h][0]},
                          "awayTeam": {"id": a, "name": teams[a][0]},
                          "homeScore": {"current": int(rng.poisson(1.4 + teams[h][1]))},
                          "awayScore": {"current": int(rng.poisson(1.0 + teams[a][1]))}}
                    ev["homeScore"]["period1"] = int(rng.binomial(ev["homeScore"]["current"], 0.45))
                    ev["awayScore"]["period1"] = int(rng.binomial(ev["awayScore"]["current"], 0.45))
                    db.upsert(con, "silver.team", P.parse_teams(ev))
                    row = P.parse_event(ev, "LIGA", season)
                    row["home_manager_id"] = f"sofa:{900 + h}"; row["away_manager_id"] = f"sofa:{900 + a}"
                    row["home_formation"] = "5-4-1" if teams[h][2] == "closed" else "4-3-3"
                    row["away_formation"] = "5-4-1" if teams[a][2] == "closed" else "4-3-3"
                    db.upsert(con, "silver.match", [row])
                    stats = []
                    for tid_, home in ((h, True), (a, False)):
                        closed = teams[tid_][2] == "closed"
                        poss = rng.normal(38 if closed else 55, 4)
                        passes = int(poss * 9)
                        stats.append({"match_id": f"sofa:{k}", "team_id": f"sofa:{tid_}",
                                      "is_home": home, "period": "ALL",
                                      "possession_pct": poss, "passes": passes,
                                      "long_balls": int(passes * (0.18 if closed else 0.08)),
                                      "crosses": int(rng.poisson(12 if closed else 18)),
                                      "tackles": int(rng.poisson(10 if closed else 18)),
                                      "interceptions": int(rng.poisson(6 if closed else 10)),
                                      "fouls": int(rng.poisson(12)), "shots": int(rng.poisson(12)),
                                      "expected_goals": float(rng.gamma(2, 0.6))})
                    halves = []
                    for per in ("1ST", "2ND"):
                        for r in stats:
                            hr = {k: (v // 2 if isinstance(v, int) and not isinstance(v, bool) else v)
                                  for k, v in r.items()}
                            hr["period"] = per
                            halves.append(hr)
                    db.upsert(con, "silver.team_match_stats", stats + halves)
    for t, (n, *_ ) in teams.items():
        con.execute("INSERT OR IGNORE INTO silver.manager (manager_id, name) VALUES (?, ?)",
                    [f"sofa:{900 + t}", f"Técnico {n}"])
    con.execute("INSERT INTO silver.competition VALUES ('LIGA','Liga',NULL,1,'league',NULL)")


def test_closed_teams_detected_and_questions(con):
    _styled_league(con)
    prof = con.execute("""SELECT t.name, s.fechado, s.defesa FROM silver.team_season_style s
                          JOIN silver.team t USING (team_id) WHERE season_label='2024'""").df()
    fechados = set(prof[prof.fechado].name)
    assert fechados == {"Retranca", "Ferrolho"}

    df = analysis.vs_estilo(con, "Alvinegro", mando="casa", so_liga=True,
                            estilo_adversario="fechado")
    assert len(df) == 1 and df.iloc[0].jogos == 2 * 2 * 1 * 2  # 2 adv x 2 turnos x 2 temporadas
    print(analysis.vs_estilo(con, "Alvinegro", mando="casa").to_string(index=False))

    est = analysis.estilos_que_funcionam(con, "Alvinegro", mando="fora")          # 1º tempo
    est_jogo = analysis.estilos_que_funcionam(con, "Alvinegro", mando="fora", periodo="jogo")
    assert {"Formação", "Construção", "Defesa", "Largura"} <= set(est.dimensao)
    # cada dimensão soma o total de jogos fora (sem contar o mesmo jogo 3x por período)
    defesa = est_jogo[est_jogo.dimensao == "Defesa"].jogos.sum()
    assert defesa <= 20
    print(est.to_string(index=False))
    placar = analysis.estilo_por_placar(con, "Alvinegro")
    assert set(placar.placar_intervalo) <= {"Vencendo", "Empatando", "Perdendo"}
    assert placar.jogos.sum() == 40

    coach = analysis.perfil_tecnico(con, "Retranca").iloc[0]
    assert coach.formacao_mais_usada == "5-4-1" and coach.defesa_tipica == "Bloco baixo"

    tit = analysis.titulos(con)
    assert len(tit) == 2 and tit.criterio.eq("liga").all()


def test_titles_league_playoff_uses_final(con):
    """Liga com mata-mata: campeão é quem vence a final, não o 1º em pontos."""
    con.execute("INSERT INTO silver.competition VALUES ('COL','Col',NULL,1,'league_playoff',NULL)")
    games = [  # (id, casa, fora, gc, gf, mata-mata, rodada, winner)
        (1, 1, 2, 3, 0, False, "1", 1), (2, 2, 1, 0, 2, False, "2", 2),  # time 1 lidera em pontos
        (3, 2, 1, 1, 1, True, "Final", 1),                               # final ida: empate
        (4, 1, 2, 0, 1, True, "Final", 2),                               # 2º jogo: time 2 vence
    ]
    for gid, h, a, hg, ag, ko, rnd, w in games:
        ev = {"id": 500 + gid, "startTimestamp": 1700000000 + gid * 86400,
              "status": {"type": "finished"}, "homeTeam": {"id": h, "name": f"T{h}"},
              "awayTeam": {"id": a, "name": f"T{a}"}, "winnerCode": w,
              "roundInfo": {"name": rnd, **({"cupRoundType": 1} if ko else {})},
              "homeScore": {"current": hg}, "awayScore": {"current": ag}}
        db.upsert(con, "silver.team", P.parse_teams(ev))
        db.upsert(con, "silver.match", [P.parse_event(ev, "COL", "2025", "league_playoff")])
        db.upsert(con, "silver.team_match_stats", [
            {"match_id": f"sofa:{500 + gid}", "team_id": f"sofa:{t}", "is_home": t == h, "period": "ALL"}
            for t in (h, a)])
    tit = con.execute("SELECT team_id, criterio FROM silver.titles WHERE competition_key='COL'").fetchall()
    assert tit == [("sofa:2", "final")]
