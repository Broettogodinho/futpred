"""CLI do projeto.

    python -m futpred.pipeline discover "Paulista"
    python -m futpred.pipeline ingest BRA_A                 # todas as temporadas >= first_season
    python -m futpred.pipeline ingest BRA_A --seasons 2024 2025
    python -m futpred.pipeline players --competition BRA_A  # perfis (contrato, valor, posições)
    python -m futpred.pipeline odds BRA_A
    python -m futpred.pipeline model BRA_A
    python -m futpred.pipeline managers                     # perfis dos técnicos
    python -m futpred.pipeline pergunta vs-estilo --time Corinthians --mando casa \
           --competicao BRA_A --estilo-adversario "Bloco baixo"
    python -m futpred.pipeline pergunta estilos-que-funcionam --time Corinthians --mando fora
    python -m futpred.pipeline fantasy projetar --temporada 2025 --rodada 10
    python -m futpred.pipeline status
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import yaml

from . import db
from . import parse_sofascore as P

CONFIG = Path(__file__).resolve().parents[2] / "config" / "competitions.yaml"


def load_config() -> dict:
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    cfg["by_key"] = {c["key"]: c for c in cfg["competitions"]}
    return cfg


def season_start_year(label: str) -> int:
    s = str(label).strip()
    if len(s) >= 4 and s[:4].isdigit():
        return int(s[:4])
    return 2000 + int(s[:2])  # '24/25'


def sync_competitions(con, cfg):
    db.upsert(con, "silver.competition", [{
        "competition_key": c["key"], "name": c["name"], "country": c["country"],
        "tier": c["tier"], "format": c["format"], "sofascore_ut_id": c.get("sofascore_ut_id"),
    } for c in cfg["competitions"]])


# ------------------------------------------------------------------ comandos
def cmd_discover(con, cfg, args):
    from .sources.sofascore import SofascoreClient
    data = SofascoreClient(con).search(args.query) or {}
    for r in data.get("results", []):
        e = r.get("entity", r)
        print(f'{e.get("id"):>7}  {e.get("name")}  ({(e.get("category") or {}).get("name")})')


def ingest_event(con, client, ev, comp, season_label) -> dict:
    eid = ev["id"]
    stats = client.event_statistics(eid)
    lineups = client.event_lineups(eid)
    incidents = client.event_incidents(eid)
    managers = client.event_managers(eid)

    match = P.parse_event(ev, comp["key"], season_label, comp["format"])
    match.update(P.parse_formations(lineups))
    mgr_ids, mgr_rows = P.parse_managers(managers)
    match.update(mgr_ids)
    team_rows = [r for per in P.PERIODS for r in P.parse_team_stats(ev, stats, incidents, per)]
    players, pstats, absences = P.parse_lineups(ev, lineups, incidents)
    match["has_team_stats"] = any(r["period"] == "ALL" for r in team_rows)
    match["has_player_stats"] = any(r["minutes"] for r in pstats)

    db.upsert(con, "silver.team", P.parse_teams(ev))
    db.upsert(con, "silver.match", [match])
    for m in mgr_rows:
        con.execute("INSERT OR IGNORE INTO silver.manager (manager_id, name, sofascore_id) "
                    "VALUES (?,?,?)", [m["manager_id"], m["name"], m["sofascore_id"]])
    db.upsert(con, "silver.team_match_stats", team_rows)
    # não sobrescreve perfis completos com a versão curta da escalação
    for p in players:
        con.execute("INSERT OR IGNORE INTO silver.player (player_id, name, birth_date, height_cm, "
                    "preferred_foot, position_main, sofascore_id) VALUES (?,?,?,?,?,?,?)",
                    [p["player_id"], p["name"], p["birth_date"], p["height_cm"],
                     p["preferred_foot"], p["position_main"], p["sofascore_id"]])
    db.upsert(con, "silver.player_match_stats", pstats)
    db.upsert(con, "silver.match_absence", absences)
    return match


def cmd_ingest(con, cfg, args):
    from .sources.sofascore import SofascoreClient
    comp = cfg["by_key"][args.competition]
    if not comp.get("sofascore_ut_id"):
        sys.exit(f"{comp['key']} sem sofascore_ut_id — rode `discover` e preencha o YAML.")
    client = SofascoreClient(con)
    seasons = client.seasons(comp["sofascore_ut_id"])
    wanted = set(args.seasons or [])
    for s in sorted(seasons, key=lambda s: season_start_year(s["year"])):
        label = s["year"]
        if season_start_year(label) < cfg["first_season"]:
            continue
        if wanted and label not in wanted and str(season_start_year(label)) not in wanted:
            continue
        db.upsert(con, "silver.season", [{"source": "sofascore", "source_season_id": s["id"],
                                          "competition_key": comp["key"], "season_label": label}])
        events = client.finished_events(comp["sofascore_ut_id"], s["id"])
        print(f"[{comp['key']} {label}] {len(events)} jogos")
        for i, ev in enumerate(events, 1):
            ingest_event(con, client, ev, comp, label)
            if i % 50 == 0:
                print(f"  {i}/{len(events)}")


def cmd_players(con, cfg, args):
    from .sources.sofascore import SofascoreClient
    client = SofascoreClient(con)
    q = """SELECT DISTINCT p.sofascore_id FROM silver.player p
           JOIN silver.player_match_stats s USING (player_id)
           JOIN silver.match m USING (match_id)
           WHERE p.sofascore_id IS NOT NULL"""
    params = []
    if args.competition:
        q += " AND m.competition_key = ?"
        params.append(args.competition)
    if args.since:
        q += " AND m.kickoff_utc >= ?"
        params.append(args.since)
    ids = [r[0] for r in con.execute(q, params).fetchall()]
    print(f"{len(ids)} atletas")
    today = date.today()
    for i, sid in enumerate(ids, 1):
        data = client.player(sid, refresh=args.refresh)
        if not data:
            continue
        player, snap = P.parse_player_profile(data, today)
        db.upsert(con, "silver.player", [player])
        db.upsert(con, "silver.player_snapshot", [snap])
        db.upsert(con, "silver.player_transfer",
                  P.parse_transfers(sid, client.player_transfers(sid, refresh=args.refresh)))
        if i % 100 == 0:
            print(f"  {i}/{len(ids)}")


def cmd_managers(con, cfg, args):
    from .sources.sofascore import SofascoreClient
    client = SofascoreClient(con)
    ids = [r[0] for r in con.execute(
        "SELECT sofascore_id FROM silver.manager WHERE sofascore_id IS NOT NULL").fetchall()]
    print(f"{len(ids)} técnicos")
    for sid in ids:
        data = client.manager(sid, refresh=args.refresh)
        if data:
            db.upsert(con, "silver.manager", [P.parse_manager_profile(data)])


def cmd_pergunta(con, cfg, args):
    from . import analysis
    analysis.cli(con, args)


def cmd_fantasy(con, cfg, args):
    import pandas as pd

    from .fantasy import projection, scoring
    pd.set_option("display.width", 200)
    if args.tipo == "pontuar":
        sc = scoring.scout_points(scoring.load_player_matches(con, args.competicao, args.temporada))
        if args.rodada:
            sc = sc[sc.round_label == str(args.rodada)]
        cols = ["name", "pos", "team_id", "minutes", "pontos"]
        print(sc.sort_values("pontos", ascending=False)[cols].head(args.top).to_string(index=False))
    elif args.tipo == "projetar":
        proj, coach = projection.project_round(con, args.competicao, args.temporada, args.rodada)
        print(proj.sort_values("projecao", ascending=False)[
            ["name", "pos", "mando", "projecao", "explicacao"]].head(args.top).to_string(index=False))
        print("\nTécnicos:\n" + coach.sort_values("proj_tecnico", ascending=False).to_string(index=False))
    elif args.tipo == "backtest":
        rounds = args.rodadas or range(5, 39, 5)
        print(projection.backtest(con, args.competicao, args.temporada, rounds).to_string(index=False))


def cmd_odds(con, cfg, args):
    from .sources import footballdata as fd
    comp = cfg["by_key"][args.competition]
    code = comp.get("footballdata_new_league")
    if not code:
        sys.exit(f"{comp['key']} sem footballdata_new_league no YAML.")
    n = fd.load_new_league(con, code, cfg["first_season"], args.csv)
    fd.link_odds_to_matches(con, comp["key"], code)
    loaded = fd.load_matches(con, comp["key"], code)
    linked, unmatched = fd.link_odds_to_matches(con, comp["key"], code)
    print(f"{n} jogos com odds, {linked} casados com a base de jogos")
    if loaded:
        print("Jogos do football-data.co.uk usados como base (temporadas sem outra fonte): "
              + ", ".join(f"{s} ({k})" for s, k in loaded.items()))
    if unmatched:
        print("Times sem correspondência (adicione em config/team_aliases.csv):")
        for name in unmatched:
            print("  ", name)


def cmd_fdorg(con, cfg, args):
    from .sources import footballdata_org as fdo
    comp = cfg["by_key"][args.competition]
    code = comp.get("footballdata_org_code")
    if not code:
        sys.exit(f"{comp['key']} sem footballdata_org_code no YAML.")
    client = fdo.FootballDataOrgClient(con)
    res = fdo.ingest(con, client, comp["key"], code, args.seasons, cfg["first_season"])
    for season, n in res.items():
        print(f"[{comp['key']} {season}] {n} jogos" + ("" if n else " (indisponível no plano)"),
              flush=True)


def cmd_apif(con, cfg, args):
    from .sources import api_football as apif
    comp = cfg["by_key"][args.competition]
    league_id = comp.get("api_football_league")
    if not league_id:
        sys.exit(f"{comp['key']} sem api_football_league no YAML.")
    client = apif.ApiFootballClient(con)
    res = apif.ingest(con, client, comp["key"], int(league_id), args.seasons)
    print(
        f"[{comp['key']}] casados={res['matched']} atualizados={res['updated']} "
        f"sem_par={res['unmatched']} requisicoes={res['requests_used']}"
        + (f" (dia: {res['daily_used']}/{res['daily_limit']})" if res["daily_used"] is not None else "")
    )
    if res["blocked_seasons"]:
        for s, msg in res["blocked_seasons"].items():
            print(f"  temporada {s} bloqueada/erro: {msg}")
    if res["quota_stopped"]:
        print("  parado por limite diário de segurança (rode novamente amanhã; o cache em bronze continua).")
    if res["unmatched"]:
        print(f"  fixtures sem par registrados em {apif.UNMATCHED_LOG}")


def cmd_model(con, cfg, args):
    from . import model, scoreline
    model.run_backtest(con, args.competition, test_seasons=args.test_seasons,
                       source=args.source)
    print("\n--- Modelo de placar (Dixon-Coles) ---")
    scoreline.run_backtest(con, args.competition, test_seasons=args.test_seasons,
                           source=args.source)
    scoreline.current_strengths(con, args.competition, source=args.source)
    print("Forças atuais em gold.team_strength.")


def cmd_status(con, cfg, args):
    print(con.execute("""
        SELECT competition_key, season_label, count(*) jogos,
               round(avg(has_team_stats::INT)*100) pct_stats_time,
               round(avg(has_player_stats::INT)*100) pct_stats_atleta
        FROM silver.match GROUP BY ALL ORDER BY 1, 2""").df().to_string(index=False))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="futpred")
    ap.add_argument("--db", default=None, help="caminho do .duckdb")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("discover"); s.add_argument("query")
    s = sub.add_parser("ingest"); s.add_argument("competition"); s.add_argument("--seasons", nargs="*")
    s = sub.add_parser("players"); s.add_argument("--competition"); s.add_argument("--since")
    s.add_argument("--refresh", action="store_true")
    s = sub.add_parser("managers"); s.add_argument("--refresh", action="store_true")
    s = sub.add_parser("pergunta", help="análises prontas (ver analysis.py)")
    s.add_argument("tipo", choices=["vs-estilo", "estilos-que-funcionam", "perfil-time",
                                    "perfil-tecnico", "emprestados", "titulos"])
    s.add_argument("--time"); s.add_argument("--tecnico"); s.add_argument("--competicao")
    s.add_argument("--temporadas", nargs="*"); s.add_argument("--mando", choices=["casa", "fora"])
    s.add_argument("--estilo-adversario")
    s.add_argument("--periodo", choices=["1T", "jogo"], default=None,
                   help="estilo medido no 1º tempo (padrão em estilos-que-funcionam) ou no jogo todo")
    s = sub.add_parser("fantasy", help="motor do fantasy (ver docs/FANTASY.md)")
    s.add_argument("tipo", choices=["pontuar", "projetar", "backtest"])
    s.add_argument("--competicao", default="BRA_A"); s.add_argument("--temporada", required=True)
    s.add_argument("--rodada"); s.add_argument("--rodadas", nargs="*")
    s.add_argument("--top", type=int, default=20)
    s = sub.add_parser("odds"); s.add_argument("competition"); s.add_argument("--csv")
    s = sub.add_parser("fdorg", help="jogos via football-data.org (chave no .env)")
    s.add_argument("competition"); s.add_argument("--seasons", nargs="*")
    s = sub.add_parser("apif", help="stats/escalações/técnicos via API-Football (chave no .env)")
    s.add_argument("competition"); s.add_argument("--seasons", nargs="*")
    s = sub.add_parser("model"); s.add_argument("competition")
    s.add_argument("--source", default=None,
                   help="fonte dos jogos (sofascore | football-data.org); padrão: a mais completa")
    s.add_argument("--test-seasons", type=int, default=2)
    sub.add_parser("status")

    args = ap.parse_args(argv)
    cfg = load_config()
    con = db.connect(args.db)
    sync_competitions(con, cfg)
    globals()[f"cmd_{args.cmd}"](con, cfg, args)


if __name__ == "__main__":
    main()
