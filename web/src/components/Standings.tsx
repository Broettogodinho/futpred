import Link from "next/link";
import { type StandingRow, toSlug } from "@/lib/data";

/** Classificação: 1º–4º e últimos 4 destacados (só em ligas com 16+ times). Sem verde. */
export function Standings({ rows, teams }: { rows: StandingRow[]; teams: Map<string, string> }) {
  const n = rows.length;
  const zone = (i: number) =>
    n < 16 ? "bg-slate-100 text-slate-600"
      : i < 4 ? "bg-indigo-700 text-white"
      : i >= n - 4 ? "bg-red-600 text-white"
      : "bg-slate-100 text-slate-600";
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm tabular-nums">
        <thead className="text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th className="py-2 text-left">#</th>
            <th className="py-2 text-left">Time</th>
            {["Pts", "J", "V", "E", "D", "GP", "GC", "SG"].map((h) => (
              <th key={h} className="py-2 text-right">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.team_id} className="border-t border-slate-200">
              <td className="py-2">
                <span className={`inline-block w-7 rounded-md text-center text-xs font-bold ${zone(i)}`}>{i + 1}</span>
              </td>
              <td className="py-2 font-semibold">
                <Link href={`/futpred/time/${toSlug(r.team_id)}`} className="hover:underline">
                  {teams.get(r.team_id) ?? r.team_id}
                </Link>
              </td>
              <td className="py-2 text-right font-bold">{r.pts}</td>
              <td className="py-2 text-right">{r.j}</td>
              <td className="py-2 text-right">{r.v}</td>
              <td className="py-2 text-right">{r.e}</td>
              <td className="py-2 text-right">{r.d}</td>
              <td className="py-2 text-right">{r.gp}</td>
              <td className="py-2 text-right">{r.gc}</td>
              <td className="py-2 text-right">{r.sg > 0 ? `+${r.sg}` : r.sg}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {n >= 16 && (
        <p className="mt-2 text-xs text-slate-500">
          <span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-indigo-700" />1º–4º
          <span className="ml-3 mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-red-600" />últimos 4
        </p>
      )}
    </div>
  );
}
