// Dados do site: tabelas pub_* do Supabase (geradas por `python -m futpred.publish`).
// Leitura com a chave publishable; as tabelas são somente leitura (RLS).
import { cacheLife } from "next/cache";

const URL = process.env.NEXT_PUBLIC_SUPABASE_URL!;
const KEY = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!;

async function rest<T>(table: string, query: string): Promise<T[]> {
  const res = await fetch(`${URL}/rest/v1/${table}?${query}`, {
    headers: { apikey: KEY, Authorization: `Bearer ${KEY}` },
  });
  if (!res.ok) throw new Error(`Supabase ${res.status} em ${table}: ${await res.text()}`);
  return res.json();
}

export type Team = { team_id: string; name: string };
export type StandingRow = {
  competition_key: string; season_label: string; team_id: string;
  j: number; pts: number; v: number; e: number; d: number; gp: number; gc: number; sg: number;
};
export type Title = { season_label: string; team_id: string; temporada_encerrada: boolean };
export type CurvePoint = { season_label: string; team_id: string; jogo: number; pontos_acumulados: number };
export type Prediction = {
  match_id: string; season_label: string; data: string; home_team_id: string; away_team_id: string;
  p_home: number; p_draw: number; p_away: number; resultado: "H" | "D" | "A";
};

// ids do banco têm ":" (fdo:1783); na URL usamos "-" (fdo-1783)
export const toSlug = (id: string) => id.replace(":", "-");
export const fromSlug = (slug: string) => slug.replace("-", ":");

export async function getTeams(): Promise<Map<string, string>> {
  "use cache";
  cacheLife("hours");
  const rows = await rest<Team>("pub_team", "select=team_id,name");
  return new Map(rows.map((r) => [r.team_id, r.name]));
}

export async function getSeasons(): Promise<string[]> {
  "use cache";
  cacheLife("hours");
  const rows = await rest<{ season_label: string }>("pub_season", "select=season_label&order=season_label.desc");
  return rows.map((r) => r.season_label);
}

export async function getStandings(season: string): Promise<StandingRow[]> {
  "use cache";
  cacheLife("hours");
  return rest<StandingRow>("pub_standings",
    `select=*&season_label=eq.${encodeURIComponent(season)}&order=pts.desc,sg.desc,gp.desc`);
}

export async function getAllStandings(): Promise<StandingRow[]> {
  "use cache";
  cacheLife("hours");
  return rest<StandingRow>("pub_standings", "select=*&order=season_label.desc,pts.desc,sg.desc,gp.desc");
}

export async function getTitles(): Promise<Title[]> {
  "use cache";
  cacheLife("hours");
  return rest<Title>("pub_titles", "select=season_label,team_id,temporada_encerrada&order=season_label.desc");
}

export async function getCurve(teamId: string): Promise<CurvePoint[]> {
  "use cache";
  cacheLife("hours");
  return rest<CurvePoint>("pub_points_curve",
    `select=season_label,team_id,jogo,pontos_acumulados&team_id=eq.${encodeURIComponent(teamId)}&order=season_label,jogo`);
}

export async function getPredictions(): Promise<Prediction[]> {
  "use cache";
  cacheLife("hours");
  return rest<Prediction>("pub_model_predictions", "select=*&order=data.desc");
}

export async function getPublishedAt(): Promise<string | null> {
  "use cache";
  cacheLife("hours");
  const rows = await rest<{ published_at: string }>("pub_meta", "select=published_at");
  return rows[0]?.published_at ?? null;
}

/** Posição de cada time em cada temporada (a classificação já vem ordenada). */
export function positions(rows: StandingRow[]): Map<string, number> {
  const pos = new Map<string, number>();
  const count = new Map<string, number>();
  for (const r of rows) {
    const n = (count.get(r.season_label) ?? 0) + 1;
    count.set(r.season_label, n);
    pos.set(`${r.season_label}|${r.team_id}`, n);
  }
  return pos;
}

// ------------------------------------------------------------ confronto
export type Strength = {
  team_id: string; ataque: number; defesa: number;
  gols_marcados_esp: number; gols_sofridos_esp: number;
};
export type ScoreParams = { base: number; mando: number; rho: number; ajustado_ate: string };
export type Halves = {
  temporada: string; team_id: string; mando: "casa" | "fora" | "todos"; jogos: number;
  gols_pro_1t: number; gols_pro_2t: number; gols_contra_1t: number; gols_contra_2t: number;
  vencendo_intervalo: number; pct_segurou_vitoria: number | null;
  perdendo_intervalo: number; pct_reagiu: number | null; viradas: number;
  empatando_intervalo: number; pts_apos_empate_intervalo: number | null;
};
export type H2H = { time_a: string; time_b: string; jogos: number; vitorias_a: number; empates: number; vitorias_b: number; desde: string };

export async function getStrengths(): Promise<Strength[]> {
  "use cache";
  cacheLife("hours");
  return rest<Strength>("pub_team_strength", "select=team_id,ataque,defesa,gols_marcados_esp,gols_sofridos_esp");
}

export async function getScoreParams(): Promise<ScoreParams> {
  "use cache";
  cacheLife("hours");
  const rows = await rest<ScoreParams>("pub_scoreline_params", "select=base,mando,rho,ajustado_ate");
  return rows[0];
}

export async function getHalves(temporada: string): Promise<Halves[]> {
  "use cache";
  cacheLife("hours");
  return rest<Halves>("pub_team_halves", `select=*&temporada=eq.${encodeURIComponent(temporada)}`);
}

export async function getH2H(): Promise<H2H[]> {
  "use cache";
  cacheLife("hours");
  return rest<H2H>("pub_head_to_head", "select=time_a,time_b,jogos,vitorias_a,empates,vitorias_b,desde");
}
