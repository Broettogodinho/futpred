"use client";

import { useMemo, useState } from "react";
import type { H2H, Halves, ScoreParams, Strength } from "@/lib/data";

type Props = {
  teams: { id: string; name: string }[];
  strengths: Strength[];
  params: ScoreParams;
  halves: Halves[];
  h2h: H2H[];
};

const MAXG = 10;
const SHOW = 6; // placares de 0 a 5 na grade

function pmf(k: number, l: number) {
  let f = 1;
  for (let i = 2; i <= k; i++) f *= i;
  return (Math.exp(-l) * l ** k) / f;
}

/** Mesma conta do modelo em Python (futpred/scoreline.py). */
function matrix(lam: number, mu: number, rho: number) {
  const M: number[][] = [];
  let tot = 0;
  for (let i = 0; i <= MAXG; i++) {
    M.push([]);
    for (let j = 0; j <= MAXG; j++) {
      let p = pmf(i, lam) * pmf(j, mu);
      if (i === 0 && j === 0) p *= Math.max(1 - lam * mu * rho, 0);
      else if (i === 0 && j === 1) p *= Math.max(1 + lam * rho, 0);
      else if (i === 1 && j === 0) p *= Math.max(1 + mu * rho, 0);
      else if (i === 1 && j === 1) p *= Math.max(1 - rho, 0);
      M[i].push(p);
      tot += p;
    }
  }
  return M.map((r) => r.map((p) => p / tot));
}

const pct = (x: number, d = 0) =>
  x.toLocaleString("pt-BR", { style: "percent", minimumFractionDigits: d, maximumFractionDigits: d });
const num = (x: number, d = 2) => x.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });

export function Confronto({ teams, strengths, params, halves, h2h }: Props) {
  const byId = useMemo(() => new Map(strengths.map((s) => [s.team_id, s])), [strengths]);
  const name = useMemo(() => new Map(teams.map((t) => [t.id, t.name])), [teams]);
  const sorted = [...teams].sort((a, b) => a.name.localeCompare(b.name, "pt-BR"));
  const top = [...strengths].sort((a, b) => b.ataque - b.defesa - (a.ataque - a.defesa));
  const [casa, setCasa] = useState(top[0]?.team_id ?? sorted[0].id);
  const [fora, setFora] = useState(top[1]?.team_id ?? sorted[1].id);

  const h = byId.get(casa)!;
  const a = byId.get(fora)!;
  const lam = Math.exp(params.base + params.mando + h.ataque + a.defesa);
  const mu = Math.exp(params.base + a.ataque + h.defesa);
  const M = matrix(lam, mu, params.rho);

  let pH = 0, pD = 0, pA = 0, over = 0, btts = 0, best = [0, 0], bestP = 0;
  M.forEach((row, i) => row.forEach((p, j) => {
    if (i > j) pH += p; else if (i === j) pD += p; else pA += p;
    if (i + j >= 3) over += p;
    if (i > 0 && j > 0) btts += p;
    if (p > bestP) { bestP = p; best = [i, j]; }
  }));
  const maxCell = Math.max(...M.slice(0, SHOW).flatMap((r) => r.slice(0, SHOW)));

  const hv = (id: string, mando: "casa" | "fora") => halves.find((x) => x.team_id === id && x.mando === mando);
  const hc = hv(casa, "casa");
  const hf = hv(fora, "fora");
  const pair = h2h.find((x) => (x.time_a === casa && x.time_b === fora) || (x.time_a === fora && x.time_b === casa));
  const [wCasa, wFora] = pair ? (pair.time_a === casa ? [pair.vitorias_a, pair.vitorias_b] : [pair.vitorias_b, pair.vitorias_a]) : [0, 0];

  const Select = ({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) => (
    <label className="block">
      <span className="text-xs font-bold uppercase tracking-wide text-slate-500">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-semibold">
        {sorted.map((t) => (
          <option key={t.id} value={t.id} disabled={t.id === (label === "Mandante" ? fora : casa)}>{t.name}</option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="space-y-8">
      <div className="grid gap-4 sm:grid-cols-[1fr_auto_1fr] sm:items-end">
        <Select label="Mandante" value={casa} onChange={setCasa} />
        <button type="button" onClick={() => { setCasa(fora); setFora(casa); }}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold hover:border-slate-500"
                aria-label="Inverter mando">⇄</button>
        <Select label="Visitante" value={fora} onChange={setFora} />
      </div>

      {/* resultado */}
      <section className="rounded-2xl bg-slate-900 p-6 text-white">
        <div className="flex items-baseline justify-between text-sm text-slate-300">
          <span>{name.get(casa)}</span><span>Empate</span><span>{name.get(fora)}</span>
        </div>
        <div className="mt-2 flex h-10 overflow-hidden rounded-lg text-sm font-bold">
          <div className="flex items-center justify-center bg-indigo-600" style={{ width: `${pH * 100}%` }}>{pct(pH)}</div>
          <div className="flex items-center justify-center bg-slate-500" style={{ width: `${pD * 100}%` }}>{pct(pD)}</div>
          <div className="flex items-center justify-center bg-amber-500 text-slate-950" style={{ width: `${pA * 100}%` }}>{pct(pA)}</div>
        </div>
        <div className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Stat label="Gols esperados" value={`${num(lam, 1)} × ${num(mu, 1)}`} />
          <Stat label="Placar mais provável" value={`${best[0]} × ${best[1]}`} sub={pct(bestP, 1)} />
          <Stat label="Mais de 2,5 gols" value={pct(over)} />
          <Stat label="Ambos marcam" value={pct(btts)} />
        </div>
      </section>

      <div className="grid gap-8 lg:grid-cols-2">
        {/* matriz de placares */}
        <section>
          <h2 className="text-lg font-bold">Probabilidade de cada placar</h2>
          <p className="mb-3 text-sm text-slate-500">Linhas: gols do {name.get(casa)}. Colunas: gols do {name.get(fora)}.</p>
          <table className="text-xs tabular-nums">
            <thead>
              <tr><th />{Array.from({ length: SHOW }, (_, j) => <th key={j} className="w-12 pb-1 text-slate-500">{j}</th>)}</tr>
            </thead>
            <tbody>
              {M.slice(0, SHOW).map((row, i) => (
                <tr key={i}>
                  <th className="pr-2 text-slate-500">{i}</th>
                  {row.slice(0, SHOW).map((p, j) => (
                    <td key={j} className="h-10 w-12 border border-white text-center"
                        style={{ background: `rgba(67, 56, 202, ${(p / maxCell) * 0.85 + 0.03})`, color: p / maxCell > 0.5 ? "white" : "#0f172a" }}>
                      {(p * 100).toLocaleString("pt-BR", { maximumFractionDigits: 1 })}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        {/* forças */}
        <section className="space-y-4">
          <h2 className="text-lg font-bold">Ataque e defesa</h2>
          <p className="text-sm text-slate-500">Gols por jogo contra um adversário médio, em campo neutro.</p>
          {[{ id: casa, s: h, cor: "bg-indigo-600" }, { id: fora, s: a, cor: "bg-amber-500" }].map(({ id, s, cor }) => (
            <div key={id} className="rounded-xl bg-white p-4 shadow-sm">
              <p className="font-bold">{name.get(id)}</p>
              <Bar label="Marca" value={s.gols_marcados_esp} cor={cor} />
              <Bar label="Sofre" value={s.gols_sofridos_esp} cor="bg-red-600" />
            </div>
          ))}
          {pair && (
            <p className="text-sm text-slate-600">
              Confronto direto desde {pair.desde}: <b>{pair.jogos} jogos</b> — {name.get(casa)} {wCasa} vitórias,
              {" "}{pair.empates} empates, {name.get(fora)} {wFora} vitórias.
            </p>
          )}
        </section>
      </div>

      {/* tempos */}
      <section>
        <h2 className="text-lg font-bold">Como cada um se comporta ao longo do jogo</h2>
        <p className="mb-3 text-sm text-slate-500">
          {name.get(casa)} jogando em casa e {name.get(fora)} jogando fora, Brasileirões 2023–2026.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          {[{ id: casa, x: hc }, { id: fora, x: hf }].map(({ id, x }) => (
            <div key={id} className="rounded-xl bg-white p-4 shadow-sm">
              <p className="font-bold">{name.get(id)} <span className="text-xs font-normal text-slate-500">{x ? `${x.jogos} jogos` : "sem dados"}</span></p>
              {x && (
                <dl className="mt-3 grid grid-cols-2 gap-3 text-sm">
                  <Info k="Gols marcados 1ºT / 2ºT" v={`${num(x.gols_pro_1t)} / ${num(x.gols_pro_2t)}`} />
                  <Info k="Gols sofridos 1ºT / 2ºT" v={`${num(x.gols_contra_1t)} / ${num(x.gols_contra_2t)}`} />
                  <Info k="Venceu após vencer no intervalo" v={x.pct_segurou_vitoria == null ? "—" : `${num(x.pct_segurou_vitoria, 0)}% (${x.vencendo_intervalo})`} />
                  <Info k="Pontuou após perder no intervalo" v={x.pct_reagiu == null ? "—" : `${num(x.pct_reagiu, 0)}% (${x.perdendo_intervalo})`} />
                  <Info k="Viradas" v={String(x.viradas)} />
                  <Info k="Pontos após empate no intervalo" v={x.pts_apos_empate_intervalo == null ? "—" : num(x.pts_apos_empate_intervalo)} />
                </dl>
              )}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div>
      <p className="text-xs uppercase tracking-wide text-slate-400">{label}</p>
      <p className="text-2xl font-extrabold">{value}</p>
      {sub && <p className="text-xs text-slate-400">{sub}</p>}
    </div>
  );
}

function Bar({ label, value, cor }: { label: string; value: number; cor: string }) {
  return (
    <div className="mt-2 flex items-center gap-3 text-sm">
      <span className="w-12 text-slate-500">{label}</span>
      <div className="h-3 flex-1 rounded bg-slate-100">
        <div className={`h-3 rounded ${cor}`} style={{ width: `${Math.min(value / 2.5, 1) * 100}%` }} />
      </div>
      <span className="w-10 text-right tabular-nums">{value.toLocaleString("pt-BR", { maximumFractionDigits: 2 })}</span>
    </div>
  );
}

function Info({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <dt className="text-xs text-slate-500">{k}</dt>
      <dd className="font-semibold tabular-nums">{v}</dd>
    </div>
  );
}
