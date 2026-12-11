import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Standings } from "@/components/Standings";
import { getSeasons, getStandings, getTeams } from "@/lib/data";

export async function generateStaticParams() {
  return (await getSeasons()).map((ano) => ({ ano }));
}

export async function generateMetadata({ params }: PageProps<"/futpred/temporadas/[ano]">): Promise<Metadata> {
  const { ano } = await params;
  return { title: `Brasileirão ${ano}` };
}

export default async function Temporada({ params }: PageProps<"/futpred/temporadas/[ano]">) {
  const { ano } = await params;
  const [rows, teams] = await Promise.all([getStandings(ano), getTeams()]);
  if (rows.length === 0) notFound();
  return (
    <div>
      <p className="text-xs font-bold uppercase tracking-widest text-amber-600">Brasileirão Série A</p>
      <h1 className="mb-6 text-3xl font-extrabold tracking-tight">Temporada {ano}</h1>
      <Standings rows={rows} teams={teams} />
    </div>
  );
}
