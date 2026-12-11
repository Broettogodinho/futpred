import type { Metadata } from "next";
import { Confronto } from "@/components/Confronto";
import { getH2H, getHalves, getScoreParams, getStrengths, getTeams } from "@/lib/data";

export const metadata: Metadata = { title: "Confronto" };

export default async function ConfrontoPage() {
  const [strengths, params, halves, h2h, names] = await Promise.all([
    getStrengths(), getScoreParams(), getHalves("Todas"), getH2H(), getTeams(),
  ]);
  const teams = strengths.map((s) => ({ id: s.team_id, name: names.get(s.team_id) ?? s.team_id }));
  const ids = new Set(teams.map((t) => t.id));

  return (
    <div className="space-y-8">
      <section>
        <p className="text-xs font-bold uppercase tracking-widest text-amber-600">Simulador</p>
        <h1 className="text-3xl font-extrabold tracking-tight">Confronto</h1>
        <p className="mt-2 max-w-2xl text-slate-600">
          Escolha dois times e veja a chance de cada placar. O modelo estima a força de ataque e de defesa de
          cada time a partir dos resultados (jogos recentes pesam mais) e o efeito do mando de campo.
          Ajustado com jogos até {new Date(params.ajustado_ate).toLocaleDateString("pt-BR", { timeZone: "UTC" })}.
        </p>
      </section>
      <Confronto teams={teams} strengths={strengths} params={params}
                 halves={halves.filter((x) => ids.has(x.team_id))}
                 h2h={h2h.filter((x) => ids.has(x.time_a) && ids.has(x.time_b))} />
      <p className="text-xs text-slate-500">
        Em breve: encaixe de estilos de jogo (pressão, verticalidade, posse) somado ao modelo.
      </p>
    </div>
  );
}
