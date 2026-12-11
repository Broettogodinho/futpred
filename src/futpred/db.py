"""Conexão DuckDB e criação do schema."""
from __future__ import annotations

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "data" / "futpred.duckdb"
_HERE = Path(__file__).parent


def connect(path: str | Path | None = None) -> duckdb.DuckDBPyConnection:
    path = Path(path) if path else DEFAULT_DB
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute((_HERE / "schema.sql").read_text(encoding="utf-8"))
    # gold só tem tabelas finais; views antigas que moravam lá agora são silver
    for (name,) in con.execute("""SELECT table_name FROM information_schema.tables
                                  WHERE table_schema = 'gold' AND table_type = 'VIEW'""").fetchall():
        con.execute(f'DROP VIEW gold."{name}"')
    con.execute((_HERE / "views.sql").read_text(encoding="utf-8"))
    con.execute((_HERE / "style.sql").read_text(encoding="utf-8"))
    return con


def upsert(con: duckdb.DuckDBPyConnection, table: str, rows: list[dict],
           replace: bool = True) -> int:
    """Insere uma lista de dicts (colunas ausentes ficam NULL).

    replace=True usa INSERT OR REPLACE (exige PRIMARY KEY na tabela).
    """
    if not rows:
        return 0
    cols = [r[1] for r in con.execute(f"PRAGMA table_info('{table}')").fetchall()]
    keep = [c for c in cols if any(c in r for r in rows)]
    data = [tuple(r.get(c) for c in keep) for r in rows]
    placeholders = ", ".join("?" for _ in keep)
    verb = "INSERT OR REPLACE" if replace else "INSERT"
    con.executemany(
        f"{verb} INTO {table} ({', '.join(keep)}) VALUES ({placeholders})", data
    )
    return len(rows)
