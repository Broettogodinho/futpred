"""Gera uma base DEMO (dados inventados) para ver o site sem fazer a coleta real.

    python -m futpred.demo                    # cria data/demo.duckdb
    FUTPRED_DB=data/demo.duckdb streamlit run app/streamlit_app.py

Times, atletas e técnicos são fictícios. Os números seguem distribuições
plausíveis para que gráficos e perguntas tenham algo para mostrar.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from . import db

TEAMS = [  # nome, força, estilo
    ("Alvinegro Paulista", 0.25, "posse"), ("Tricolor Carioca", 0.15, "pressao"),
    ("Verde Imperial", 0.35, "posse"), ("Rubro-Negro do Sul", 0.10, "contra"),
    ("Celeste Mineiro", 0.05, "retranca"), ("Colorado Gaúcho", 0.15, "pressao"),
    ("Leão da Ilha", -0.10, "retranca"), ("Tigre do Norte", -0.05, "contra"),
    ("Azulão Baiano", -0.15, "retranca"), ("Fortaleza Litoral", 0.0, "pressao"),
    ("Guerreiro Serrano", -0.20, "contra"), ("Furacão Paranaense", 0.10, "posse"),
]
STYLE = {  # posse, % bola longa, cruzamentos, desarmes, formação
    "posse":    (58, 0.07, 16, 15, "4-3-3"),
    "pressao":  (52, 0.09, 18, 21, "4-2-3-1"),
    "contra":   (42, 0.14, 13, 17, "4-4-2"),
    "retranca": (38, 0.17, 11, 12, "5-4-1"),
}
POS = ["G"] + ["D"] * 4 + ["M"] * 4 + ["F"] * 2 + ["G", "D", "D", "M", "M", "F", "F"]
FIRST = ["Lucas", "Gabriel", "Matheus", "Pedro", "Rafael", "Vitor", "Bruno", "Diego",
         "Thiago", "Caio", "Felipe", "André", "Igor", "Renan", "Danilo", "Murilo"]
LAST = ["Silva", "Souza", "Oliveira", "Pereira", "Lima", "Costa", "Ramos", "Rocha",
        "Alves", "Nunes", "Barros", "Freitas", "Teixeira", "Moraes", "Cardoso", "Pinto"]


def build(path: str | Path, seasons=("2023", "2024", "2025"), seed=7):
    path = Path(path)
    if path.exists():
        path.unlink()
    con = db.connect(path)
    rng = np.random.default_rng(seed)
    con.execute("INSERT INTO silver.competition VALUES "
                "('DEMO','Liga Demo (dados fictícios)','BRA',1,'league',NULL)")

    team_ids = [f"demo:t{i}" for i in range(len(TEAMS))]
    db.upsert(con, "silver.team", [{"team_id": t, "name": n, "country": "BRA"}
                                   for t, (n, *_) in zip(team_ids, TEAMS)])

    # técnicos: o do time 1 troca para o time 7 na última temporada
    mgrs = {t: f"demo:m{i}" for i, t in enumerate(team_ids)}
    db.upsert(con, "silver.manager", [
        {"manager_id": m, "name": f"Prof. {LAST[i % len(LAST)]} {chr(65 + i)}.",
         "nationality": "BRA", "preferred_formation": STYLE[TEAMS[i][2]][4]}
        for i, m in enumerate(mgrs.values())])

    # elenco
    squad, players, snaps, transfers = {}, [], [], []
    pid = 0
    for ti, t in enumerate(team_ids):
        squad[t] = []
        for pos in POS:
            pid += 1
            p = f"demo:p{pid}"
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            players.append({"player_id": p, "name": name,
                            "birth_date": date(1990, 1, 1) + timedelta(days=int(rng.integers(0, 4000))),
                            "height_cm": int(rng.normal(182 if pos in "GD" else 176, 5)),
                            "preferred_foot": rng.choice(["Right", "Left"], p=[.75, .25]),
                            "position_main": pos,
                            "position_secondary": {"D": "M", "M": "F", "F": "M", "G": None}[pos]})
            snaps.append({"player_id": p, "snapshot_date": date(2025, 12, 1), "source": "demo",
                          "team_id": t, "market_value_eur": int(rng.lognormal(14.5, 0.9)),
                          "contract_until": date(2026 + int(rng.integers(0, 4)), 12, 31)})
            joined = date(2019 + int(rng.integers(0, 6)), 1, 15)
            loan = rng.random() < 0.12
            src = team_ids[(ti + 3) % len(team_ids)]
            transfers.append({"player_id": p, "source": "demo", "transfer_date": joined,
                              "from_team_id": src if loan else None,
                              "from_team_name": TEAMS[(ti + 3) % len(TEAMS)][0] if loan else "Base",
                              "to_team_id": t, "to_team_name": TEAMS[ti][0],
                              "transfer_type": "loan" if loan else "transfer",
                              "fee_eur": None if loan else int(rng.lognormal(13, 1))})
            squad[t].append((p, pos))
    db.upsert(con, "silver.player", players)
    db.upsert(con, "silver.player_snapshot", snaps)
    db.upsert(con, "silver.player_transfer", transfers)

    strength = np.array([s for _, s, _ in TEAMS])
    buf = {"silver.match": [], "silver.team_match_stats": [],
           "silver.player_match_stats": [], "silver.match_absence": []}
    k = 0
    for si, season in enumerate(seasons):
        strength = 0.8 * strength + rng.normal(0, 0.08, len(TEAMS))
        start = datetime(int(season), 4, 10, 19)
        fixtures = [(h, a) for h in range(len(TEAMS)) for a in range(len(TEAMS)) if h != a]
        rng.shuffle(fixtures)
        for n, (h, a) in enumerate(fixtures):
            k += 1
            mid = f"demo:g{k}"
            kick = start + timedelta(days=int(n // 6) * 3 + int(n % 6 > 2))
            lam_h = np.exp(0.30 + strength[h] - 0.8 * strength[a])
            lam_a = np.exp(0.05 + strength[a] - 0.8 * strength[h])
            hg, ag = int(rng.poisson(lam_h)), int(rng.poisson(lam_a))
            hht, aht = int(rng.binomial(hg, .45)), int(rng.binomial(ag, .45))
            th, ta = team_ids[h], team_ids[a]
            mh = mgrs[th]
            if si == len(seasons) - 1 and h == 7:
                mh = mgrs[team_ids[1]]  # técnico que trocou de clube
            ma = mgrs[ta] if not (si == len(seasons) - 1 and a == 7) else mgrs[team_ids[1]]
            buf["silver.match"].append({
                "match_id": mid, "source": "demo", "competition_key": "DEMO",
                "season_label": season, "kickoff_utc": kick, "round_label": str(n // 6 + 1),
                "is_knockout": False, "home_team_id": th, "away_team_id": ta,
                "home_goals": hg, "away_goals": ag, "home_goals_ht": hht, "away_goals_ht": aht,
                "status": "finished", "winner_code": 1 if hg > ag else 2 if ag > hg else 3,
                "home_formation": STYLE[TEAMS[h][2]][4], "away_formation": STYLE[TEAMS[a][2]][4],
                "home_manager_id": mh, "away_manager_id": ma,
                "has_team_stats": True, "has_player_stats": True})

            rows = []
            for ti_, t, home, lam, gf in ((h, th, True, lam_h, hg), (a, ta, False, lam_a, ag)):
                poss0, longp, cross, tack, _ = STYLE[TEAMS[ti_][2]]
                full = {}
                for per, frac in (("1ST", .5), ("2ND", .5)):
                    poss = float(np.clip(rng.normal(poss0, 5), 25, 75))
                    passes = int(poss * 9 * frac * 2 * frac + rng.normal(0, 15))
                    r = {"match_id": mid, "team_id": t, "is_home": home, "period": per,
                         "possession_pct": round(poss, 1), "passes": max(passes, 60),
                         "passes_accurate": int(max(passes, 60) * rng.uniform(.75, .9)),
                         "long_balls": int(max(passes, 60) * longp * rng.uniform(.7, 1.3)),
                         "crosses": int(rng.poisson(cross * frac)),
                         "tackles": int(rng.poisson(tack * frac)),
                         "interceptions": int(rng.poisson(5)),
                         "fouls": int(rng.poisson(6)), "offsides": int(rng.poisson(1)),
                         "corners": int(rng.poisson(2.5 + lam)),
                         "shots": int(rng.poisson(5 * lam + 2)),
                         "big_chances": int(rng.poisson(lam * .9)),
                         "expected_goals": round(float(rng.gamma(2, lam * .3)), 2)}
                    r["shots_on_target"] = int(rng.binomial(r["shots"], .35))
                    rows.append(r)
                    for c, v in r.items():
                        if isinstance(v, (int, float)) and not isinstance(v, bool) and c != "possession_pct":
                            full[c] = full.get(c, 0) + v
                    full.setdefault("_poss", []).append(poss)
                rows.append({**{c: v for c, v in full.items() if c != "_poss"},
                             "match_id": mid, "team_id": t, "is_home": home, "period": "ALL",
                             "possession_pct": round(float(np.mean(full["_poss"])), 1),
                             "yellow_cards": int(rng.poisson(2)), "red_cards": int(rng.random() < .05),
                             "penalties_scored": int(rng.random() < .1), "penalties_missed": 0})
            # possessão complementar (casa + fora = 100)
            for per in ("1ST", "2ND", "ALL"):
                hr = next(r for r in rows if r["team_id"] == th and r["period"] == per)
                ar = next(r for r in rows if r["team_id"] == ta and r["period"] == per)
                tot = hr["possession_pct"] + ar["possession_pct"]
                hr["possession_pct"] = round(100 * hr["possession_pct"] / tot, 1)
                ar["possession_pct"] = round(100 - hr["possession_pct"], 1)
            buf["silver.team_match_stats"].extend(rows)

            pstats, absences = [], []
            for t, gf in ((th, hg), (ta, ag)):
                sq = squad[t]
                out = [sq[i] for i in rng.choice(len(sq), size=int(rng.integers(0, 3)), replace=False)
                       if i not in (0,)]
                avail = [x for x in sq if x not in out]
                starters = [x for x in avail if x[1] == "G"][:1] + \
                           [x for x in avail if x[1] != "G"][:10]
                subs = [x for x in avail if x not in starters][:3]
                scorers = rng.choice([p for p, pos in starters + subs if pos in "MF"] or [starters[-1][0]],
                                     size=gf, replace=True) if gf else []
                for p, reason in ((p, rng.choice(["injury", "suspension"], p=[.7, .3])) for p, _ in out):
                    absences.append({"match_id": mid, "player_id": p, "team_id": t, "reason": reason})
                for i, (p, pos) in enumerate(starters + subs):
                    starter = i < len(starters)
                    mins = 90 if starter else int(rng.integers(10, 35))
                    att = pos in "MF"
                    pt = int(rng.normal(45 if pos == "M" else 30, 10) * mins / 90)
                    pstats.append({
                        "match_id": mid, "player_id": p, "team_id": t, "is_starter": starter,
                        "minutes": mins, "position_played": pos,
                        "passes_total": max(pt, 0), "passes_accurate": int(max(pt, 0) * rng.uniform(.7, .92)),
                        "key_passes": int(rng.poisson(1.2 if att else .3)),
                        "assists": int(rng.random() < (.12 if att else .02)),
                        "shots_on_target": int(rng.poisson(.8 if pos == "F" else .2)),
                        "shots_off_target": int(rng.poisson(.7 if att else .1)),
                        "shots_blocked": int(rng.poisson(.3 if att else .05)),
                        "dribbles_attempted": (da := int(rng.poisson(2.5 if att else .4))),
                        "dribbles_won": int(rng.binomial(da, .5)),
                        "tackles": int(rng.poisson(2.2 if pos in "DM" else .6)),
                        "ball_recoveries": int(rng.poisson(4 if pos in "DM" else 2)),
                        "interceptions": int(rng.poisson(1.3 if pos == "D" else .4)),
                        "fouls_committed": int(rng.poisson(1)), "fouls_suffered": int(rng.poisson(1.1)),
                        "errors_lead_to_shot": int(rng.random() < .04),
                        "errors_lead_to_goal": int(rng.random() < .01),
                        "saves": int(rng.poisson(3)) if pos == "G" else 0,
                        "goals": int(sum(1 for s in scorers if s == p)),
                        "yellow_cards": int(rng.random() < .12), "red_cards": int(rng.random() < .01),
                        "rating": round(float(np.clip(rng.normal(6.9, .5), 5.5, 9.5)), 1)})
            buf["silver.player_match_stats"].extend(pstats)
            buf["silver.match_absence"].extend(absences)
    import pandas as pd
    for table, rows in buf.items():  # carga em bloco (muito mais rápido que linha a linha)
        df = pd.DataFrame(rows)
        con.register("tmp_buf", df)
        con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM tmp_buf")
        con.unregister("tmp_buf")
    con.close()
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(db.ROOT / "data" / "demo.duckdb"))
    args = ap.parse_args()
    p = build(args.out)
    print(f"Base demo criada em {p}")
    print(f"Rode:  FUTPRED_DB={p} streamlit run app/streamlit_app.py")


if __name__ == "__main__":
    main()
