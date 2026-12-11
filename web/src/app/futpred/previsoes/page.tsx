import type { Metadata } from "next";
import { getPredictions, getTeams } from "@/lib/data";

export const metadata: Metadata = { title: "Modelo de previsão" };

const pct = (x: number, d: number) =>
  x.toLocaleString("pt-BR", { style: "percent", minimumFractionDigits: d, maximumFractionDigits: d });

const OUT = { H: "Mandante", D: "Empate", A: "Visitante" } as const;

export default async function Previsoes() {
  const [preds, teams] = await Promise.all([getPredictions(), getTeams()]);
  const bySeason = new Map<string, typeof preds>();
  for (const p of preds) bySeason.set(p.season_label, [...(bySeason.get(p.season_label) ?? []), p]);

  const stats = [...bySeason.entries()].sort().map(([season, ps]) => {
    let ll = 0, hits = 0;
    for (const p of ps) {
      const prob = { H: p.p_home, D: p.p_draw, A: p.p_away };
      ll -= Math.log(Math.max(prob[p.resultado], 1e-6));
      const pick = (Object.keys(prob) as (keyof typeof prob)[]).reduce((a, b) => (prob[a] >= prob[b] ? a : b));
      if (pick === p.resultado) hits++;
    }
    return { season, n: ps.length, logloss: ll / ps.length, acerto: hits / ps.length };
  });
  const recent = preds.slice(0, 20);

  return (
    <div className="space-y-8">
      <section>
        <p className="text-xs font-bold uppercase tracking-widest text-amber-600">Modelo</p>
        <h1 className="text-3xl font-extrabold tracking-tight">Previsão de resultados</h1>
        <p className="mt-2 max-w-2xl text-slate-600">
          Rating Elo dos times + forma recente, numa regressão logística treinada só com jogos anteriores.
          Cada temporada abaixo foi prevista sem o modelo ter visto nenhum jogo dela (backtest).
        </p>
      </section>

      <section className="grid gap-4 sm:grid-cols-3">
        {stats.map((s) => (
          <div key={s.season} className="rounded-xl bg-white p-4 shadow-sm">
            <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Temporada {s.season}</p>
            <p className="mt-1 text-2xl font-extrabold">{pct(s.acerto, 1)} de acerto</p>
            <p className="text-xs text-slate-500">
              log loss {s.logloss.toLocaleString("pt-BR", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} (chutar ⅓ para tudo = 1,099) · {s.n} jogos
            </p>
          </div>
        ))}
      </section>

      <section>
        <h2 className="mb-3 text-xl font-bold">Jogos mais recentes do teste</h2>
        <table className="w-full text-sm tabular-nums">
          <thead className="text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="py-2 text-left">Data</th><th className="py-2 text-left">Jogo</th>
              <th className="py-2 text-right">Mandante</th><th className="py-2 text-right">Empate</th>
              <th className="py-2 text-right">Visitante</th><th className="py-2 text-right">Resultado</th>
            </tr>
          </thead>
          <tbody>
            {recent.map((p) => (
              <tr key={p.match_id} className="border-t border-slate-200">
                <td className="py-2 text-slate-500">{new Date(p.data).toLocaleDateString("pt-BR", { timeZone: "UTC" })}</td>
                <td className="py-2">{teams.get(p.home_team_id)} × {teams.get(p.away_team_id)}</td>
                {[p.p_home, p.p_draw, p.p_away].map((v, i) => (
                  <td key={i} className={`py-2 text-right ${"HDA"[i] === p.resultado ? "font-bold text-indigo-700" : ""}`}>
                    {pct(v, 0)}
                  </td>
                ))}
                <td className="py-2 text-right">{OUT[p.resultado]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
