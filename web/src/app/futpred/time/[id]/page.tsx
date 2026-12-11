import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { fromSlug, getAllStandings, getCurve, getTeams, getTitles, positions, toSlug } from "@/lib/data";

export async function generateStaticParams() {
  const teams = await getTeams();
  return [...teams.keys()].map((id) => ({ id: toSlug(id) }));
}

export async function generateMetadata({ params }: PageProps<"/futpred/time/[id]">): Promise<Metadata> {
  const { id } = await params;
  const teams = await getTeams();
  return { title: teams.get(fromSlug(id)) ?? "Time" };
}

export default async function Time({ params }: PageProps<"/futpred/time/[id]">) {
  const { id: slug } = await params;
  const id = fromSlug(slug);
  const [teams, all, titles, curve] = await Promise.all([getTeams(), getAllStandings(), getTitles(), getCurve(id)]);
  const name = teams.get(id);
  if (!name) notFound();

  const pos = positions(all);
  const mine = all.filter((r) => r.team_id === id);
  const won = titles.filter((t) => t.team_id === id).map((t) => t.season_label);
  const last = mine[0];
  const lastCurve = curve.filter((c) => c.season_label === last?.season_label);
  const maxPts = Math.max(...lastCurve.map((c) => c.pontos_acumulados), 1);

  return (
    <div className="space-y-8">
      <section>
        <p className="text-xs font-bold uppercase tracking-widest text-amber-600">Time</p>
        <h1 className="text-3xl font-extrabold tracking-tight">{name}</h1>
        <p className="mt-1 text-slate-600">
          {mine.length} temporadas na Série A desde {mine.at(-1)?.season_label}
          {won.length > 0 && <> · campeão em {won.sort().join(", ")}</>}
        </p>
      </section>

      {last && (
        <section>
          <h2 className="mb-3 text-xl font-bold">Pontos acumulados em {last.season_label}</h2>
          <div className="flex h-40 items-end gap-[2px] rounded-xl bg-white p-4 shadow-sm">
            {lastCurve.map((c) => (
              <div key={c.jogo} title={`Jogo ${c.jogo}: ${c.pontos_acumulados} pts`}
                   className="flex-1 rounded-t bg-indigo-600"
                   style={{ height: `${(100 * c.pontos_acumulados) / maxPts}%` }} />
            ))}
          </div>
        </section>
      )}

      <section>
        <h2 className="mb-3 text-xl font-bold">Temporada a temporada</h2>
        <table className="w-full text-sm tabular-nums">
          <thead className="text-xs uppercase tracking-wide text-slate-500">
            <tr>
              {["Temporada", "Posição", "Pts", "V", "E", "D", "GP", "GC"].map((h, i) => (
                <th key={h} className={`py-2 ${i ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {mine.map((r) => (
              <tr key={r.season_label} className="border-t border-slate-200">
                <td className="py-2">
                  <Link href={`/futpred/temporadas/${r.season_label}`} className="hover:underline">{r.season_label}</Link>
                </td>
                <td className="py-2 text-right font-bold">{pos.get(`${r.season_label}|${id}`)}º</td>
                <td className="py-2 text-right">{r.pts}</td>
                <td className="py-2 text-right">{r.v}</td>
                <td className="py-2 text-right">{r.e}</td>
                <td className="py-2 text-right">{r.d}</td>
                <td className="py-2 text-right">{r.gp}</td>
                <td className="py-2 text-right">{r.gc}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
