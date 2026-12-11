"""Transfermarkt via dataset aberto transfermarkt-datasets (dcaribou, licença CC0).

Mesmo conteúdo do Kaggle `davidcariboo/player-scores`, baixado do link público do
mantenedor (sem conta, sem scraping). Atualização pausada em 06/07/2026.

Carrega para o silver, só o que toca o Brasileirão:
- silver.team_xref (source 'transfermarkt'): clube TM -> nosso team_id, casado pelos
  jogos (mesma data ±1 dia e mesmo placar), sem depender de nome;
- silver.player ('tm:<id>'): dados pessoais e posição;
- silver.player_snapshot: histórico de valor de mercado + foto atual (contrato, empresário);
- silver.player_transfer: transferências (valor 0 = livre OU empréstimo: o dataset não separa);
- silver.tm_player_match: titular, minutos, gols, assistências e cartões por jogo (2025+).

Site público: só análises derivadas (valor do elenco, desempenho x valor...) com crédito
"valores de mercado: Transfermarkt"; nunca a tabela bruta nem empresários (KAN-72).

    python -m futpred.sources.transfermarkt            # baixa (se preciso) e carrega
    python -m futpred.sources.transfermarkt --dir PASTA  # CSVs já extraídos
"""
from __future__ import annotations

import argparse
import hashlib
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb

SOURCE = "transfermarkt"
ZIP_URL = "https://pub-e682421888d945d684bcae8890b0ec20.r2.dev/data/transfermarkt-datasets.zip"
DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "transfermarkt"
TABLES = ["clubs", "games", "players", "player_valuations", "transfers"]


# ------------------------------------------------------------------ bronze
def download(dest: Path = DATA_DIR, url: str = ZIP_URL) -> Path:
    """Baixa o zip (se ainda não existe) e devolve o caminho."""
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / "transfermarkt-datasets.zip"
    if not path.exists():
        import requests
        with requests.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
    return path


def extract(zip_path: Path) -> tuple[Path, str]:
    """Extrai numa pasta por versão (sha256 do zip) e devolve (pasta, sha)."""
    h = hashlib.sha256()
    with open(zip_path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sha = h.hexdigest()
    out = zip_path.parent / f"raw_{sha[:12]}"
    if not out.exists():
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(out)
    return out, sha


def register_raw(con: duckdb.DuckDBPyConnection, url: str, sha: str, n_bytes: int) -> None:
    """Bronze: registra a versão do arquivo (o conteúdo fica no disco, em data/transfermarkt)."""
    con.execute("INSERT OR IGNORE INTO bronze.raw_file VALUES (?, ?, ?, ?, ?, NULL)",
                [SOURCE, url, sha, datetime.now(timezone.utc).replace(tzinfo=None), n_bytes])


def _find(csv_dir: Path, table: str) -> str:
    for name in (f"{table}.csv.gz", f"{table}.csv"):
        hits = list(csv_dir.rglob(name))
        if hits:
            return hits[0].as_posix()
    raise FileNotFoundError(f"{table}.csv(.gz) não encontrado em {csv_dir}")


# ------------------------------------------------------------------ silver
def load(con: duckdb.DuckDBPyConnection, csv_dir: Path, tm_competition: str = "BRA1",
         competition_key: str = "BRA_A", verbose: bool = True) -> dict:
    csv_dir = Path(csv_dir)
    for t in TABLES:
        con.execute(f"CREATE OR REPLACE TEMP VIEW tm_{t} AS "
                    f"SELECT * FROM read_csv_auto('{_find(csv_dir, t)}', header=true)")
    # data da foto atual (contrato/empresário): o dado mais recente do dataset
    as_of = con.execute("""SELECT greatest((SELECT max(date) FROM tm_games),
                                           (SELECT max(date) FROM tm_player_valuations))""").fetchone()[0]

    # 1. clube TM -> team_id: voto pelos jogos casados (data ±1 dia, placar igual)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE tm_club_map AS
        WITH pares AS (
            SELECT g.home_club_id AS tm, m.home_team_id AS team_id
            FROM tm_games g JOIN silver.match m
              ON m.competition_key = '{competition_key}'
             AND abs(date_diff('day', CAST(m.kickoff_utc AS DATE), g.date)) <= 1
             AND m.home_goals = g.home_club_goals AND m.away_goals = g.away_club_goals
            WHERE g.competition_id = '{tm_competition}'
            UNION ALL
            SELECT g.away_club_id, m.away_team_id
            FROM tm_games g JOIN silver.match m
              ON m.competition_key = '{competition_key}'
             AND abs(date_diff('day', CAST(m.kickoff_utc AS DATE), g.date)) <= 1
             AND m.home_goals = g.home_club_goals AND m.away_goals = g.away_club_goals
            WHERE g.competition_id = '{tm_competition}'
        ), votos AS (
            SELECT tm, team_id, count(*) n,
                   row_number() OVER (PARTITION BY tm ORDER BY count(*) DESC) rk,
                   sum(count(*)) OVER (PARTITION BY tm) total
            FROM pares GROUP BY tm, team_id
        )
        -- exige maioria clara: o mesmo par data+placar pode coincidir por acaso
        SELECT tm, team_id, n, total FROM votos WHERE rk = 1 AND n >= 3 AND n * 2 > total
    """)
    con.execute("DELETE FROM silver.team_xref WHERE source = ?", [SOURCE])
    con.execute(f"INSERT INTO silver.team_xref SELECT '{SOURCE}', tm, team_id FROM tm_club_map")
    con.execute("""UPDATE silver.team t SET transfermarkt_id = c.tm
                   FROM tm_club_map c WHERE c.team_id = t.team_id""")

    team = "coalesce(cm.team_id, 'tm:' || CAST({col} AS VARCHAR))"

    # 2. atletas no escopo: passaram por clube do Brasileirão (atual, valor ou transferência)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE tm_scope AS
        SELECT player_id FROM tm_players WHERE current_club_domestic_competition_id = '{tm_competition}'
        UNION SELECT player_id FROM tm_player_valuations
              WHERE player_club_domestic_competition_id = '{tm_competition}'
        UNION SELECT player_id FROM tm_transfers
              WHERE from_club_id IN (SELECT tm FROM tm_club_map)
                 OR to_club_id IN (SELECT tm FROM tm_club_map)
    """)

    con.execute("DELETE FROM silver.player WHERE player_id LIKE 'tm:%'")
    con.execute("""
        INSERT INTO silver.player (player_id, name, birth_date, height_cm, preferred_foot,
                                   position_main, transfermarkt_id)
        SELECT 'tm:' || p.player_id, p.name, CAST(p.date_of_birth AS DATE), p.height_in_cm,
               p.foot, p.sub_position, p.player_id
        FROM tm_players p JOIN tm_scope USING (player_id)
    """)

    # 3. snapshots: histórico de valor + foto atual (contrato/empresário) em as_of
    con.execute("DELETE FROM silver.player_snapshot WHERE source = ?", [SOURCE])
    con.execute(f"""
        INSERT INTO silver.player_snapshot
            (player_id, snapshot_date, source, team_id, market_value_eur, contract_until, agent)
        SELECT player_id, snapshot_date, '{SOURCE}',
               arg_max(team_id, prio), arg_max(market_value_eur, prio),
               max(contract_until), max(agent)
        FROM (
            SELECT 'tm:' || v.player_id AS player_id, v.date AS snapshot_date,
                   {team.format(col='v.current_club_id')} AS team_id,
                   v.market_value_in_eur AS market_value_eur,
                   NULL::DATE AS contract_until, NULL AS agent, 0 AS prio
            FROM tm_player_valuations v JOIN tm_scope USING (player_id)
            LEFT JOIN tm_club_map cm ON cm.tm = v.current_club_id
            UNION ALL
            SELECT 'tm:' || p.player_id, DATE '{as_of}',
                   {team.format(col='p.current_club_id')},
                   p.market_value_in_eur, CAST(p.contract_expiration_date AS DATE), p.agent_name, 1
            FROM tm_players p JOIN tm_scope USING (player_id)
            LEFT JOIN tm_club_map cm ON cm.tm = p.current_club_id
        ) GROUP BY player_id, snapshot_date
    """)

    # 4. transferências (valor 0 = livre ou empréstimo; data futura = volta de empréstimo agendada)
    con.execute("DELETE FROM silver.player_transfer WHERE source = ?", [SOURCE])
    con.execute(f"""
        INSERT INTO silver.player_transfer
        SELECT 'tm:' || t.player_id, '{SOURCE}', t.transfer_date,
               any_value({team.format(col='t.from_club_id').replace('cm.', 'cf.')}),
               any_value(t.from_club_name),
               {team.format(col='t.to_club_id').replace('cm.', 'ct.')},
               any_value(t.to_club_name),
               CASE WHEN max(t.transfer_fee) > 0 THEN 'transfer' ELSE 'other' END,
               CAST(max(t.transfer_fee) AS BIGINT)
        FROM tm_transfers t JOIN tm_scope USING (player_id)
        LEFT JOIN tm_club_map cf ON cf.tm = t.from_club_id
        LEFT JOIN tm_club_map ct ON ct.tm = t.to_club_id
        GROUP BY t.player_id, t.transfer_date, 6
    """)

    # 5. participação por jogo (escalação + eventos), ligada ao nosso match_id
    n_app = _load_appearances(con, csv_dir, tm_competition, competition_key)

    stats = {
        "as_of": str(as_of),
        "clubes_casados": con.execute("SELECT count(*) FROM tm_club_map").fetchone()[0],
        "clubes_tm_no_campeonato": con.execute(
            f"SELECT count(DISTINCT c) FROM (SELECT home_club_id c FROM tm_games WHERE competition_id='{tm_competition}' "
            f"UNION SELECT away_club_id FROM tm_games WHERE competition_id='{tm_competition}')").fetchone()[0],
        "atletas": con.execute("SELECT count(*) FROM silver.player WHERE player_id LIKE 'tm:%'").fetchone()[0],
        "snapshots": con.execute("SELECT count(*) FROM silver.player_snapshot WHERE source=?", [SOURCE]).fetchone()[0],
        "transferencias": con.execute("SELECT count(*) FROM silver.player_transfer WHERE source=?", [SOURCE]).fetchone()[0],
        "participacoes": n_app,
    }
    if verbose:
        for k, v in stats.items():
            print(f"  {k}: {v}")
        sem = con.execute(f"""
            SELECT DISTINCT c.name FROM tm_clubs c
            WHERE c.club_id IN (SELECT home_club_id FROM tm_games WHERE competition_id='{tm_competition}')
              AND c.club_id NOT IN (SELECT tm FROM tm_club_map) ORDER BY 1""").fetchall()
        if sem:
            print("  clubes sem par:", ", ".join(r[0] for r in sem))
    return stats


def _load_appearances(con: duckdb.DuckDBPyConnection, csv_dir: Path, tm_competition: str,
                      competition_key: str) -> int:
    """silver.tm_player_match: titular/reserva pela escalação; minutos pelas substituições
    (titular sai no minuto da troca, reserva entra e joga até 90); gols, assistências e
    cartões pelos eventos. Exige tm_club_map (clubes já casados)."""
    try:
        lineups, events = _find(csv_dir, "game_lineups"), _find(csv_dir, "game_events")
    except FileNotFoundError:
        return 0
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE tm_game_match AS
        SELECT g.game_id, any_value(m.match_id) AS match_id
        FROM tm_games g
        JOIN tm_club_map h ON h.tm = g.home_club_id
        JOIN tm_club_map a ON a.tm = g.away_club_id
        JOIN silver.match m ON m.competition_key = '{competition_key}'
         AND m.home_team_id = h.team_id AND m.away_team_id = a.team_id
         AND abs(date_diff('day', CAST(m.kickoff_utc AS DATE), g.date)) <= 1
        WHERE g.competition_id = '{tm_competition}'
        GROUP BY g.game_id
    """)
    con.execute("DELETE FROM silver.tm_player_match")
    con.execute(f"""
        INSERT INTO silver.tm_player_match
        WITH lu AS (
            SELECT gm.match_id, l.game_id, l.player_id, l.club_id,
                   l.type = 'starting_lineup' AS st, any_value(l.position) AS position
            FROM read_csv_auto('{lineups}', header=true) l JOIN tm_game_match gm USING (game_id)
            GROUP BY ALL
        ), ev AS (
            SELECT e.* FROM read_csv_auto('{events}', header=true) e
            WHERE e.game_id IN (SELECT game_id FROM tm_game_match)
        ),
        sai AS (SELECT game_id, player_id, min(minute) m FROM ev WHERE type = 'Substitutions' GROUP BY ALL),
        entra AS (SELECT game_id, player_in_id AS player_id, min(minute) m FROM ev
                  WHERE type = 'Substitutions' AND player_in_id IS NOT NULL GROUP BY ALL),
        gol AS (SELECT game_id, player_id, count(*) n FROM ev WHERE type = 'Goals' GROUP BY ALL),
        ast AS (SELECT game_id, player_assist_id AS player_id, count(*) n FROM ev
                WHERE type = 'Goals' AND player_assist_id IS NOT NULL GROUP BY ALL),
        cart AS (SELECT game_id, player_id,
                        count(*) FILTER (WHERE description ILIKE '%yellow%' AND description NOT ILIKE '%second yellow%') am,
                        count(*) FILTER (WHERE description ILIKE '%red%') vm
                 FROM ev WHERE type = 'Cards' GROUP BY ALL)
        SELECT lu.match_id, 'tm:' || lu.player_id, coalesce(cm.team_id, 'tm:' || lu.club_id), lu.st,
               CASE WHEN lu.st THEN coalesce(least(sai.m, 90), 90)
                    WHEN entra.m IS NOT NULL THEN greatest(90 - entra.m, 1) ELSE 0 END,
               lu.position, coalesce(gol.n, 0), coalesce(ast.n, 0), coalesce(cart.am, 0), coalesce(cart.vm, 0)
        FROM lu
        LEFT JOIN tm_club_map cm ON cm.tm = lu.club_id
        LEFT JOIN sai USING (game_id, player_id) LEFT JOIN entra USING (game_id, player_id)
        LEFT JOIN gol USING (game_id, player_id) LEFT JOIN ast USING (game_id, player_id)
        LEFT JOIN cart USING (game_id, player_id)
    """)
    return con.execute("SELECT count(*) FROM silver.tm_player_match").fetchone()[0]


def main(argv: list[str] | None = None) -> None:
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    from futpred import db
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", help="pasta com os CSVs já extraídos (pula download)")
    ap.add_argument("--db", help="arquivo DuckDB (padrão data/futpred.duckdb)")
    args = ap.parse_args(argv)
    con = db.connect(args.db)
    if args.dir:
        csv_dir = Path(args.dir)
    else:
        zip_path = download()
        csv_dir, sha = extract(zip_path)
        register_raw(con, ZIP_URL, sha, zip_path.stat().st_size)
    load(con, csv_dir)
    con.close()


if __name__ == "__main__":
    main()
