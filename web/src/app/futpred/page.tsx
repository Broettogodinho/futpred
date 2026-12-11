import Link from "next/link";
import { Standings } from "@/components/Standings";
import { getPublishedAt, getSeasons, getStandings, getTeams, getTitles, toSlug } from "@/lib/data";

export default async function Home() {
  const [seasons, teams, titles, publishedAt] = await Promise.all([
    getSeasons(), getTeams(), getTitles(), getPublishedAt(),
  ]);
  const season = seasons[0];
  const rows = await getStandings(season);
  const leader = rows[0];
  const champs = new Map<string, number>();
  for (const t of titles) champs.set(t.team_id, (champs.get(t.team_id) ?? 0) + 1);
  const topChamps = [...champs.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3);

  return (
    <div className="space-y-10">
      <section>
        <p className="text-xs font-bold uppercase tracking-widest text-amber-600">Brasileirão Série A</p>
        <h1 className="mt-1 text-3xl font-extrabold tracking-tight">
          {seasons.length} temporadas, {seasons.at(-1)}–{season}
        </h1>
        <p className="mt-2 max-w-2xl text-slate-600">
          Classificações, desempenho por time e um modelo de previsão de resultados comparado com o
          mercado de apostas.
        </p>
      </section>

      <section className="grid gap-4 sm:grid-cols-3">
        <Card label={`Campeão ${season}`} value={teams.get(leader.team_id) ?? "—"} sub={`${leader.pts} pontos`} />
        <Card
          label="Mais títulos no período"
          value={teams.get(topChamps[0][0]) ?? "—"}
          sub={topChamps.map(([id, n]) => `${teams.get(id)} ${n}`).join(" · ")}
        />
        <Card label="Jogos na base" value={`${seasons.length * 380 - 1}`.replace(/\B(?=(\d{3})+(?!\d))/g, ".")}
              sub={publishedAt ? `atualizado em ${new Date(publishedAt).toLocaleDateString("pt-BR")}` : ""} />
      </section>

      <section>
        <div className="mb-3 flex items-baseline justify-between">
          <h2 className="text-xl font-bold">Classificação {season}</h2>
          <Link href="/futpred/temporadas" className="text-sm text-indigo-700 hover:underline">outras temporadas →</Link>
        </div>
        <Standings rows={rows} teams={teams} />
      </section>

      <section>
        <h2 className="mb-3 text-xl font-bold">Campeões</h2>
        <ul className="grid gap-2 sm:grid-cols-2">
          {titles.map((t) => (
            <li key={t.season_label} className="flex justify-between rounded-lg bg-white px-4 py-2 shadow-sm">
              <span className="text-slate-500">{t.season_label}</span>
              <Link href={`/futpred/time/${toSlug(t.team_id)}`} className="font-semibold hover:underline">
                {teams.get(t.team_id)}
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function Card({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl border-t-4 border-indigo-700 bg-white p-4 shadow-sm">
      <p className="text-xs font-bold uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-extrabold">{value}</p>
      {sub && <p className="mt-1 text-xs text-slate-500">{sub}</p>}
    </div>
  );
}
