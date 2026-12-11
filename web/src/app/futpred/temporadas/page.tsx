import type { Metadata } from "next";
import Link from "next/link";
import { getSeasons, getTeams, getTitles } from "@/lib/data";

export const metadata: Metadata = { title: "Temporadas" };

export default async function Temporadas() {
  const [seasons, titles, teams] = await Promise.all([getSeasons(), getTitles(), getTeams()]);
  const champ = new Map(titles.map((t) => [t.season_label, t.team_id]));
  return (
    <div>
      <h1 className="mb-6 text-3xl font-extrabold tracking-tight">Temporadas</h1>
      <ul className="grid gap-3 sm:grid-cols-3">
        {seasons.map((s) => (
          <li key={s}>
            <Link href={`/futpred/temporadas/${s}`}
                  className="block rounded-xl bg-white p-4 shadow-sm hover:ring-2 hover:ring-indigo-600">
              <p className="text-2xl font-extrabold">{s}</p>
              <p className="text-sm text-slate-500">Campeão: {teams.get(champ.get(s) ?? "") ?? "—"}</p>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
