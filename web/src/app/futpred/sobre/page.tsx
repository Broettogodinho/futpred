import type { Metadata } from "next";

export const metadata: Metadata = { title: "Sobre" };

export default function Sobre() {
  return (
    <article className="max-w-2xl space-y-4 text-slate-700">
      <h1 className="text-3xl font-extrabold tracking-tight text-slate-900">Sobre o futpred</h1>
      <p>
        Projeto pessoal de análise de dados de futebol: classificações, desempenho dos times e um modelo
        de previsão de resultados do Brasileirão Série A, de 2016 em diante.
      </p>
      <h2 className="pt-2 text-xl font-bold text-slate-900">Como funciona</h2>
      <ul className="list-disc space-y-1 pl-5">
        <li>Os dados são organizados em camadas (bruto → tratado → análises) num banco DuckDB local.</li>
        <li>Só as análises derivadas são publicadas aqui; os dados brutos das fontes não são redistribuídos.</li>
        <li>O modelo de previsão é avaliado contra as odds de fechamento do mercado, o teste mais honesto.</li>
      </ul>
      <h2 className="pt-2 text-xl font-bold text-slate-900">Fontes</h2>
      <p>Resultados: football-data.org e football-data.co.uk.</p>
    </article>
  );
}
