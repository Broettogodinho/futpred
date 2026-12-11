"""Modelo de placar: matriz coerente, forças recuperadas e backtest sem olhar o futuro."""
import numpy as np
import pandas as pd
import duckdb

from futpred import scoreline as sl


def _league(n_seasons=3, seed=7):
    """Liga sintética: 'forte' marca muito, 'fraco' sofre muito."""
    rng = np.random.default_rng(seed)
    teams = ["forte", "fraco"] + [f"t{i}" for i in range(8)]
    att = {t: 0.0 for t in teams} | {"forte": 0.5, "fraco": -0.3}
    dfn = {t: 0.0 for t in teams} | {"forte": -0.3, "fraco": 0.4}
    rows, day = [], pd.Timestamp("2020-01-01")
    for s in range(n_seasons):
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                lam = np.exp(0.1 + 0.3 + att[h] + dfn[a]); mu = np.exp(0.1 + att[a] + dfn[h])
                rows.append({"match_id": f"m{len(rows)}", "season_label": str(2020 + s),
                             "kickoff_utc": day, "home_team_id": h, "away_team_id": a,
                             "home_goals": rng.poisson(lam), "away_goals": rng.poisson(mu)})
                day += pd.Timedelta(hours=8)
    return pd.DataFrame(rows)


def test_matrix_is_a_distribution():
    M = sl.score_matrix(1.6, 1.1, -0.05)
    assert abs(M.sum() - 1) < 1e-9 and (M >= 0).all()
    s = sl.summarize(M)
    assert abs(s["p_home"] + s["p_draw"] + s["p_away"] - 1) < 1e-9
    assert s["p_home"] > s["p_away"]
    assert 0 < s["p_over25"] < 1 and 0 < s["p_btts"] < 1


def test_fit_recovers_strengths():
    df = _league()
    f = sl.fit(df, df.kickoff_utc.max() + pd.Timedelta(days=1))
    assert f.attack["forte"] > f.attack["fraco"]
    assert f.defense["fraco"] > f.defense["forte"]
    assert f.home > 0
    p = sl.predict_row(f, "forte", "fraco")
    assert p["p_home"] > 0.6


def test_fit_uses_only_past():
    df = _league()
    cut = df.kickoff_utc.iloc[200]
    f1 = sl.fit(df, cut)
    f2 = sl.fit(df[df.kickoff_utc < cut], cut)  # sem o futuro: mesmo ajuste
    assert abs(f1.attack["forte"] - f2.attack["forte"]) < 1e-9


def test_backtest_and_strengths_on_db(tmp_path):
    con = duckdb.connect(str(tmp_path / "t.duckdb"))
    con.execute("CREATE SCHEMA silver; CREATE SCHEMA gold")
    df = _league(4)
    con.register("d", df.assign(competition_key="X", source="s", status="finished"))
    con.execute("CREATE TABLE silver.match AS SELECT * FROM d")
    con.execute("CREATE TABLE silver.match_odds (match_id VARCHAR, odds_home DOUBLE, "
                "odds_draw DOUBLE, odds_away DOUBLE)")
    rows = sl.run_backtest(con, "X", test_seasons=1, verbose=False)
    assert rows[0]["placar (Dixon-Coles)"]["n"] == 90
    st = sl.current_strengths(con, "X")
    assert st.set_index("team_id").loc["forte", "gols_marcados_esp"] > \
        st.set_index("team_id").loc["fraco", "gols_marcados_esp"]
    assert con.execute("SELECT count(*) FROM gold.scoreline_params").fetchone()[0] == 1
