"""Publica o export público (data/publico.duckdb) no Supabase, para o site em web/.

    python -m futpred.export      # 1) gera data/publico.duckdb (só análises derivadas)
    python -m futpred.publish     # 2) copia para o Postgres do Supabase como public.pub_<tabela>

Regras:
- Só sobe o que está no export público (a fronteira continua sendo export.py).
- Cada tabela pub_* tem RLS ligado e uma política de SOMENTE LEITURA para anon/authenticated:
  o site lê com a chave publishable, ninguém grava pela API.
- Tudo numa transação: o site nunca vê uma tabela pela metade. Tabelas pub_* que saíram
  do export são removidas.

Conexão pelo .env: SUPABASE_DB_HOST/PORT/USER/NAME + SUPABASE_PASSWORD (session pooler, IPv4).
"""
from __future__ import annotations

import argparse
import io
import os
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "pub_"

PG_TYPES = {
    "VARCHAR": "text", "BOOLEAN": "boolean", "DATE": "date",
    "TINYINT": "bigint", "SMALLINT": "bigint", "INTEGER": "bigint", "BIGINT": "bigint",
    "HUGEINT": "numeric", "UTINYINT": "bigint", "USMALLINT": "bigint", "UINTEGER": "bigint",
    "UBIGINT": "numeric", "FLOAT": "double precision", "DOUBLE": "double precision",
    "TIMESTAMP": "timestamp", "TIMESTAMP WITH TIME ZONE": "timestamptz",
}


def env(name: str) -> str:
    val = os.environ.get(name)
    dotenv = ROOT / ".env"
    if val is None and dotenv.exists():
        for line in dotenv.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="):
                val = line.split("=", 1)[1].strip()
    if not val:
        raise SystemExit(f"Falta {name} no .env")
    return val


def pg_type(duck_type: str) -> str:
    t = duck_type.upper()
    if t.startswith("DECIMAL"):
        return "numeric"
    return PG_TYPES.get(t, "text")  # listas/structs viram texto


def connect_pg():
    import psycopg
    return psycopg.connect(host=env("SUPABASE_DB_HOST"), port=int(env("SUPABASE_DB_PORT")),
                           user=env("SUPABASE_DB_USER"), dbname=env("SUPABASE_DB_NAME"),
                           password=env("SUPABASE_PASSWORD"), sslmode="require",
                           connect_timeout=20)


def publish(src: Path, pg) -> dict[str, int]:
    duck = duckdb.connect(str(src), read_only=True)
    tables = [r[0] for r in duck.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='main' ORDER BY 1"
    ).fetchall()]
    counts = {}
    with pg.transaction(), pg.cursor() as cur:
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE %s",
                    (PREFIX + "%",))
        existing = {r[0] for r in cur.fetchall()}
        for t in tables:
            name = PREFIX + t
            cols = duck.execute(f"DESCRIBE {t}").fetchall()  # (nome, tipo, ...)
            ddl = ", ".join(f'"{c[0]}" {pg_type(c[1])}' for c in cols)
            cur.execute(f'DROP TABLE IF EXISTS public."{name}"')
            cur.execute(f'CREATE TABLE public."{name}" ({ddl})')
            df = duck.execute(f"SELECT * FROM {t}").df()
            buf = io.StringIO()
            df.to_csv(buf, index=False, header=False, na_rep="\\N")
            buf.seek(0)
            col_list = ", ".join(f'"{c[0]}"' for c in cols)
            with cur.copy(f'COPY public."{name}" ({col_list}) FROM STDIN '
                          "WITH (FORMAT csv, NULL '\\N')") as cp:
                cp.write(buf.getvalue())
            cur.execute(f'ALTER TABLE public."{name}" ENABLE ROW LEVEL SECURITY')
            cur.execute(f'CREATE POLICY leitura_publica ON public."{name}" '
                        "FOR SELECT TO anon, authenticated USING (true)")
            cur.execute(f'REVOKE ALL ON public."{name}" FROM anon, authenticated')
            cur.execute(f'GRANT SELECT ON public."{name}" TO anon, authenticated')
            counts[name] = len(df)
        for old in existing - set(counts):
            cur.execute(f'DROP TABLE public."{old}"')
        # quando foi publicado (o site mostra "dados atualizados em ...")
        cur.execute(f'DROP TABLE IF EXISTS public."{PREFIX}meta"')
        cur.execute(f'CREATE TABLE public."{PREFIX}meta" (published_at timestamptz)')
        cur.execute(f'INSERT INTO public."{PREFIX}meta" VALUES (%s)',
                    (datetime.now(timezone.utc),))
        cur.execute(f'ALTER TABLE public."{PREFIX}meta" ENABLE ROW LEVEL SECURITY')
        cur.execute(f'CREATE POLICY leitura_publica ON public."{PREFIX}meta" '
                    "FOR SELECT TO anon, authenticated USING (true)")
        cur.execute(f'GRANT SELECT ON public."{PREFIX}meta" TO anon, authenticated')
        cur.execute("NOTIFY pgrst, 'reload schema'")  # API do Supabase enxerga as tabelas novas
    duck.close()
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(prog="futpred.publish")
    ap.add_argument("--src", default=str(ROOT / "data" / "publico.duckdb"))
    args = ap.parse_args(argv)
    src = Path(args.src)
    if not src.exists():
        raise SystemExit(f"{src} não existe. Rode antes: python -m futpred.export")
    with connect_pg() as pg:
        counts = publish(src, pg)
    for k, v in counts.items():
        print(f"  {k:<28} {v:>7} linhas")
    print(f"Publicado no Supabase: {len(counts)} tabelas (somente leitura para o site).")


if __name__ == "__main__":
    main()
