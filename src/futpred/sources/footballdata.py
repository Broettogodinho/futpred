"""football-data.co.uk — placares + odds de fechamento (benchmark do modelo).

Ligas "novas" (Brasil, Argentina, MLS...): https://www.football-data.co.uk/new/BRA.csv
Sem chave, sem scraping. Se o modelo não bater a odd de fechamento, ele ainda
não tem valor preditivo real — este é o teste mais honesto.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

NEW_URL = "https://www.football-data.co.uk/new/{code}.csv"
ALIASES = Path(__file__).resolve().parents[3] / "config" / "team_aliases.csv"

# ordem de preferência: Pinnacle fechamento > média fechamento > abertura
ODDS_COLS = [("PSCH", "PSCD", "PSCA"), ("AvgCH", "AvgCD", "AvgCA"),
             ("PH", "PD", "PA"), ("AvgH", "AvgD", "AvgA"), ("B365CH", "B365CD", "B365CA")]


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    s = s.lower().replace("-", " ").replace(".", " ")
    # não remover sufixos de estado (MG/PR/GO): distinguem Atlético-MG de Athletico-PR
    for junk in (" fc", " ec", " sc", " fbpa", " saf"):
        if s.endswith(junk):
            s = s[: -len(junk)]
    return " ".join(s.split())


RAW_SOURCE = "football-data.co.uk"


def _fetch_text(src: str) -> str:
    if re.match(r"https?://", src):
        import requests
        resp = requests.get(src, timeout=60)
        resp.raise_for_status()
        return resp.content.decode("utf-8-sig", errors="replace")
    return Path(src).read_text(encoding="utf-8-sig", errors="replace")


def save_raw(con: duckdb.DuckDBPyConnection, code: str, url: str, text: str) -> str:
    """Bronze: guarda o arquivo como veio (nova linha só se o conteúdo mudou) e
    atualiza bronze.footballdata_csv_<code> com a versão atual, todas as colunas como texto."""
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    con.execute("""INSERT OR IGNORE INTO bronze.raw_file VALUES (?, ?, ?, ?, ?, ?)""",
                [RAW_SOURCE, url, sha, datetime.now(timezone.utc).replace(tzinfo=None),
                 len(text.encode("utf-8")), text])
    raw = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    raw.insert(0, "sha256", sha)
    raw.insert(0, "league", code)
    con.register("tmp_raw", raw)
    con.execute(f"CREATE OR REPLACE TABLE bronze.footballdata_csv_{code.lower()} AS "
                "SELECT * FROM tmp_raw")
    con.unregister("tmp_raw")
    return sha


def load_new_league(con: duckdb.DuckDBPyConnection, code: str, first_season: int = 2016,
                    csv_path: str | None = None) -> int:
    url = csv_path or NEW_URL.format(code=code)
    text = _fetch_text(url)
    save_raw(con, code, url, text)
    df = pd.read_csv(io.StringIO(text))
    df = df[df["Season"].astype(str).str[:4].astype(int) >= first_season]
    triples = [c for c in ODDS_COLS if all(x in df.columns for x in c)]
    if not triples:
        raise ValueError(f"Nenhuma coluna de odds encontrada: {list(df.columns)}")
    # jogo a jogo, a melhor fonte disponível (ex.: Pinnacle some em 2026 -> média de fechamento)
    odds = pd.DataFrame(index=df.index, columns=["h", "d", "a"], dtype=float)
    for c in triples:
        vals = df[list(c)].set_axis(["h", "d", "a"], axis=1).astype(float)
        fill = odds.isna().any(axis=1) & vals.notna().all(axis=1)
        odds.loc[fill] = vals.loc[fill]
    out = pd.DataFrame({
        "source": "football-data",
        "league": code,
        "season_label": df["Season"].astype(str),
        "match_date": pd.to_datetime(df["Date"], dayfirst=True).dt.date,
        "home_name": df["Home"], "away_name": df["Away"],
        "home_goals": df["HG"], "away_goals": df["AG"],
        "odds_home": odds["h"], "odds_draw": odds["d"], "odds_away": odds["a"],
    })
    con.execute("DELETE FROM silver.match_odds WHERE source='football-data' AND league=?", [code])
    con.register("tmp_odds", out)
    con.execute("INSERT INTO silver.match_odds BY NAME SELECT * FROM tmp_odds")
    con.unregister("tmp_odds")
    return len(out)


def _alias_map() -> dict[str, str]:
    """team_aliases.csv: nome_footballdata,team_id  (correções manuais)."""
    if not ALIASES.exists():
        return {}
    with ALIASES.open(encoding="utf-8") as f:
        return {norm(r["footballdata_name"]): r["team_id"] for r in csv.DictReader(f)}


def link_odds_to_matches(con: duckdb.DuckDBPyConnection, competition_key: str,
                         league_code: str) -> tuple[int, list[str]]:
    """Casa odds com silver.match por data (±1 dia) + nomes dos times.

    Retorna (jogos casados, nomes de time sem correspondência).
    """
    teams = con.execute("""
        SELECT DISTINCT t.team_id, t.name FROM silver.team t
        JOIN silver.match m ON t.team_id IN (m.home_team_id, m.away_team_id)
        WHERE m.competition_key = ?""", [competition_key]).fetchall()
    lookup = {norm(n): t for t, n in teams}
    known = {t for t, _ in teams}
    lookup.update({k: v for k, v in _alias_map().items() if v in known})

    odds = con.execute("""SELECT home_name FROM silver.match_odds WHERE league=?
                          UNION SELECT away_name FROM silver.match_odds WHERE league=?""",
                       [league_code, league_code]).fetchall()
    unmatched = sorted({h for (h,) in odds if norm(h) not in lookup})

    mapping = pd.DataFrame([(raw, lookup[norm(raw)]) for (raw,) in odds if norm(raw) in lookup],
                           columns=["raw", "team_id"])
    con.register("tmp_map", mapping)
    con.execute("""
        UPDATE silver.match_odds o SET match_id = m.match_id
        FROM tmp_map h, tmp_map a, silver.match m
        WHERE o.league = ? AND h.raw = o.home_name AND a.raw = o.away_name
          AND m.home_team_id = h.team_id AND m.away_team_id = a.team_id
          AND abs(date_diff('day', CAST(m.kickoff_utc AS DATE), o.match_date)) <= 1
    """, [league_code])
    con.unregister("tmp_map")
    n = con.execute("SELECT count(*) FROM silver.match_odds WHERE league=? AND match_id IS NOT NULL",
                    [league_code]).fetchone()[0]
    return n, unmatched


def load_matches(con: duckdb.DuckDBPyConnection, competition_key: str, league_code: str,
                 min_other: int = 300) -> dict[str, int]:
    """Usa os jogos do CSV como base de jogos nas temporadas que nenhuma outra fonte cobre.

    Times já conhecidos na competição (ou via team_aliases.csv) mantêm o id existente,
    para o Elo seguir contínuo entre fontes; os demais ganham id 'fdc:<nome>'.
    Retorna {temporada: jogos gravados}.
    """
    from ..db import upsert
    covered = {s for (s,) in con.execute("""
        SELECT season_label FROM silver.match
        WHERE competition_key = ? AND source <> 'football-data'
        GROUP BY 1 HAVING count(*) >= ?""", [competition_key, min_other]).fetchall()}
    teams = con.execute("""
        SELECT DISTINCT t.team_id, t.name FROM silver.team t
        JOIN silver.match m ON t.team_id IN (m.home_team_id, m.away_team_id)
        WHERE m.competition_key = ?""", [competition_key]).fetchall()
    lookup = {norm(n): t for t, n in teams}
    known = {t for t, _ in teams}
    lookup.update({k: v for k, v in _alias_map().items() if v in known})

    rows = con.execute("""
        SELECT rowid, season_label, match_date, home_name, away_name, home_goals, away_goals
        FROM silver.match_odds WHERE source = 'football-data' AND league = ?
          AND home_goals IS NOT NULL""", [league_code]).df()
    rows = rows[~rows.season_label.isin(covered)]

    def tid(name: str) -> str:
        return lookup.get(norm(name)) or "fdc:" + norm(name).replace(" ", "-")

    new_teams, matches, link = {}, [], []
    for r in rows.itertuples():
        h, a = tid(r.home_name), tid(r.away_name)
        for t, n in ((h, r.home_name), (a, r.away_name)):
            if t.startswith("fdc:"):
                new_teams[t] = {"team_id": t, "name": n, "footballdata_name": n}
        mid = f"fdc:{league_code}:{r.match_date}:{h}:{a}"
        hg, ag = int(r.home_goals), int(r.away_goals)
        matches.append({
            "match_id": mid, "source": "football-data", "competition_key": competition_key,
            "season_label": r.season_label, "kickoff_utc": pd.Timestamp(r.match_date),
            "is_knockout": False, "home_team_id": h, "away_team_id": a,
            "home_goals": hg, "away_goals": ag, "status": "finished",
            "winner_code": 1 if hg > ag else 2 if hg < ag else 3,
        })
        link.append((mid, r.rowid))
    upsert(con, "silver.team", list(new_teams.values()))
    upsert(con, "silver.match", matches)
    if link:
        con.register("tmp_link", pd.DataFrame(link, columns=["match_id", "rid"]))
        con.execute("""UPDATE silver.match_odds o SET match_id = l.match_id
                       FROM tmp_link l WHERE o.rowid = l.rid""")
        con.unregister("tmp_link")
    out: dict[str, int] = {}
    for m in matches:
        out[m["season_label"]] = out.get(m["season_label"], 0) + 1
    return dict(sorted(out.items()))
