"""Cópias da base para ferramentas de BI.

    python -m futpred.bi metabase      # data/metabase.duckdb (uso local, Metabase)

O Metabase segura o arquivo aberto enquanto roda; por isso ele lê uma CÓPIA, e o
pipeline continua gravando em data/futpred.duckdb sem conflito. Para atualizar: rode de
novo, REINICIE o Metabase (o driver DuckDB mantém a versão antiga aberta na memória) e
clique em Admin > Bancos de dados > futpred > "Sincronizar o esquema".

- silver.*  copiado como tabela
- gold.*    views materializadas como tabelas (mais rápido para explorar)
- bronze.*  copiado como está (respostas cruas, arquivos versionados e views legíveis)
- Formato de armazenamento compatível com o DuckDB do driver do Metabase (1.5).
"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import db

ROOT = Path(__file__).resolve().parents[2]
STORAGE_VERSION = "v1.5.0"   # DuckDB embutido no driver metabase_duckdb_driver 1.5.x


def build_copy(src_path: str | Path | None, out: Path) -> dict[str, int]:
    con = db.connect(src_path)          # recria as views gold com a versão atual do código
    tmp = out.with_suffix(".tmp.duckdb")
    for p in (tmp, Path(str(tmp) + ".wal")):
        p.unlink(missing_ok=True)
    con.execute(f"ATTACH '{tmp.as_posix()}' AS bi (STORAGE_VERSION '{STORAGE_VERSION}')")
    objs = con.execute("""
        SELECT table_schema, table_name, table_type FROM information_schema.tables
        WHERE table_catalog = current_database() AND table_schema IN ('bronze', 'silver', 'gold')
        ORDER BY 1, 2""").fetchall()
    counts = {}
    for schema in ("bronze", "silver", "gold"):
        con.execute(f"CREATE SCHEMA bi.{schema}")
    for schema, name, _ in objs:
        con.execute(f"CREATE TABLE bi.{schema}.{name} AS SELECT * FROM {schema}.{name}")
        counts[f"{schema}.{name}"] = con.execute(
            f"SELECT count(*) FROM bi.{schema}.{name}").fetchone()[0]
    con.execute("DETACH bi")
    con.close()
    out.unlink(missing_ok=True)
    tmp.replace(out)
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(prog="futpred.bi")
    ap.add_argument("alvo", choices=["metabase"])
    ap.add_argument("--src", default=None, help="base de origem (padrão: data/futpred.duckdb)")
    ap.add_argument("--out", default=str(ROOT / "data" / "metabase.duckdb"))
    args = ap.parse_args(argv)
    counts = build_copy(args.src, Path(args.out))
    filled = {k: v for k, v in counts.items() if v}
    print(f"{args.out}: {len(counts)} tabelas ({len(filled)} com dados)")
    for k, v in filled.items():
        print(f"  {k:<40} {v:>8}")


if __name__ == "__main__":
    main()
