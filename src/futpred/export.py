"""Camada de publicação: gera um arquivo SÓ com análises (nenhum dado bruto).

    python -m futpred.export                       # data/futpred.duckdb -> data/publico.duckdb
    python -m futpred.export --src data/demo.duckdb --out data/publico_demo.duckdb

Regra: o site público lê APENAS o arquivo gerado aqui. O export não tem lógica:
copia as tabelas gold listadas em PUBLIC (todo cálculo mora em futpred.gold).
Tabela fora da lista não aparece em público.

Entra (análise derivada):
  classificação e campeões (resultados), perfil tático com percentis e rótulos,
  curva de pontos, perfil de técnico, respostas às perguntas (aproveitamento por
  estilo), percentis de atletas por 90 min, métricas do modelo.
Não entra (dado bruto):
  estatísticas jogo a jogo, contagens por atleta, escalações, transferências,
  valores de mercado, payloads da fonte.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from . import db, gold

# tabelas gold publicadas (as ausentes na base, ex.: modelo ainda não rodado, são puladas)
PUBLIC = [
    "competition", "season", "team", "standings", "titles", "points_curve",
    "team_profile", "coach_profile", "coach_by_club",
    "answer_vs_style", "answer_own_style", "answer_score_state",
    "player_percentiles", "team_halves", "head_to_head",
    "team_strength", "scoreline_params", "model_predictions",
]


def export(src_path: str | Path, out_path: str | Path, rebuild_gold: bool = True) -> dict[str, int]:
    src_path, out_path = Path(src_path), Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()
    src = db.connect(src_path)
    if rebuild_gold:
        gold.build(src)
    have = {r[0] for r in src.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'gold'").fetchall()}
    src.execute(f"ATTACH '{out_path}' AS pub")
    counts = {}
    for name in PUBLIC:
        if name not in have:
            continue
        src.execute(f"CREATE TABLE pub.main.{name} AS SELECT * FROM gold.{name}")
        counts[name] = src.execute(f"SELECT count(*) FROM pub.main.{name}").fetchone()[0]
    src.execute("""CREATE TABLE pub.main.meta AS SELECT ? AS gerado_em, ? AS nota""",
                [datetime.now(timezone.utc).replace(tzinfo=None),
                 "Somente análises derivadas. Dados brutos de partidas e atletas não são publicados."])
    src.execute("DETACH pub")
    src.close()
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(db.DEFAULT_DB))
    ap.add_argument("--out", default=str(db.ROOT / "data" / "publico.duckdb"))
    args = ap.parse_args()
    counts = export(args.src, args.out)
    for k, v in counts.items():
        print(f"  {k:<22} {v:>8} linhas")
    print(f"Export público gerado em {args.out}")


if __name__ == "__main__":
    main()
