import Link from "next/link";

const TRAJETORIA = [
  { periodo: "2024 – hoje", texto: "Analista de BI e dados: pipelines, modelagem dimensional e painéis estratégicos" },
  { periodo: "2021 – 2024", texto: "Suporte e análise de sistemas: SQL, integrações e e-commerce" },
  { periodo: "até 2020", texto: "Educação Física: desempenho esportivo e alta performance" },
];

const COMPETENCIAS = [
  "SQL avançado", "Python", "R", "PySpark", "Power BI (DAX, RLS)", "BigQuery",
  "Star Schema", "ETL / APIs REST", "Machine Learning", "MongoDB · Neo4j",
];

const SERVICOS = [
  {
    titulo: "Engenharia e análise de dados",
    texto: "Coleta, organização em camadas (bronze, silver, gold) e bases prontas para responder perguntas de negócio.",
  },
  {
    titulo: "Modelos preditivos",
    texto: "Modelos estatísticos e de machine learning com validação honesta: backtest, log loss e comparação com benchmarks de mercado.",
  },
  {
    titulo: "Dashboards e BI",
    texto: "Painéis em Metabase, Power BI ou sob medida, com indicadores que a equipe realmente usa.",
  },
  {
    titulo: "Produtos digitais",
    texto: "Sites e aplicações web ligados aos seus dados, do protótipo à publicação.",
  },
];

export default function Home() {
  return (
    <main>
      <section className="bg-slate-950 text-white">
        <div className="mx-auto max-w-5xl px-4 py-20">
          <p className="text-xs font-bold uppercase tracking-widest text-amber-400">Dados e tecnologia</p>
          <h1 className="mt-3 max-w-3xl text-4xl font-extrabold leading-tight tracking-tight sm:text-5xl">
            Transformamos dados em decisões e produtos.
          </h1>
          <p className="mt-4 max-w-2xl text-lg text-slate-300">
            A BBG Solutions desenvolve soluções de análise de dados, modelos preditivos e produtos digitais —
            do dado cru ao resultado publicado.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link href="/futpred" className="rounded-lg bg-amber-400 px-5 py-2.5 font-semibold text-slate-950 hover:bg-amber-300">
              Ver o futpred
            </Link>
            <a href="#contato" className="rounded-lg border border-slate-600 px-5 py-2.5 font-semibold hover:border-slate-400">
              Fale comigo
            </a>
          </div>
        </div>
      </section>

      <div className="mx-auto max-w-5xl space-y-20 px-4 py-16">
        <section id="sobre" className="grid gap-8 sm:grid-cols-[1fr_2fr]">
          <div>
            <p className="text-xs font-bold uppercase tracking-widest text-indigo-700">Quem faz</p>
            <h2 className="mt-1 text-2xl font-extrabold">Bruno Broetto Godinho</h2>
            <p className="text-slate-500">Fundador · Analista de BI e Dados</p>
            <dl className="mt-6 space-y-3 text-sm">
              {TRAJETORIA.map((t) => (
                <div key={t.periodo} className="border-l-2 border-amber-400 pl-3">
                  <dt className="text-xs font-semibold text-slate-500">{t.periodo}</dt>
                  <dd className="text-slate-800">{t.texto}</dd>
                </div>
              ))}
            </dl>
          </div>
          <div className="space-y-4 text-slate-700">
            <p>
              Analista de BI e dados, formado em Análise de Sistemas e pós-graduado em Ciências da Computação.
              Hoje cuido da arquitetura de dados e de painéis estratégicos de produtividade usados pela força de
              vendas e pela diretoria de uma indústria farmacêutica — antes, passei por varejo, food service e
              franquias, sempre no caminho do dado cru ao indicador que vira decisão.
            </p>
            <p>
              Antes da tecnologia, foram 10 anos na Educação Física trabalhando com desempenho esportivo e alta
              performance. Dessa fase vieram a disciplina, o foco em resultado — e o interesse por medir
              desempenho, que hoje aparece no <Link href="/futpred" className="font-semibold text-indigo-700 hover:underline">futpred</Link>.
            </p>
            <p>
              A BBG Solutions junta essas duas coisas: tratar dado com rigor de engenharia e entregar algo que
              as pessoas usem de verdade.
            </p>
            <ul className="flex flex-wrap gap-2 pt-2 text-xs">
              {COMPETENCIAS.map((c) => (
                <li key={c} className="rounded-full bg-indigo-50 px-3 py-1 font-medium text-indigo-800">{c}</li>
              ))}
            </ul>
          </div>
        </section>

        <section id="servicos">
          <p className="text-xs font-bold uppercase tracking-widest text-indigo-700">O que fazemos</p>
          <h2 className="mt-1 text-2xl font-extrabold">Serviços</h2>
          <div className="mt-6 grid gap-4 sm:grid-cols-2">
            {SERVICOS.map((s) => (
              <div key={s.titulo} className="rounded-xl border-t-4 border-indigo-700 bg-white p-5 shadow-sm">
                <h3 className="font-bold">{s.titulo}</h3>
                <p className="mt-2 text-sm text-slate-600">{s.texto}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="projetos">
          <p className="text-xs font-bold uppercase tracking-widest text-indigo-700">Portfólio</p>
          <h2 className="mt-1 text-2xl font-extrabold">Projetos</h2>
          <Link href="/futpred"
                className="mt-6 block rounded-2xl bg-slate-900 p-8 text-white shadow-lg transition hover:bg-slate-800">
            <p className="text-2xl font-extrabold">fut<span className="text-amber-400">pred</span></p>
            <p className="mt-2 max-w-2xl text-slate-300">
              Plataforma de dados do Brasileirão: 11 temporadas organizadas, perfil tático de times, um
              modelo de previsão comparado com o mercado de apostas e, em breve, o <b>futpred Fantasy</b>.
            </p>
            <ul className="mt-4 flex flex-wrap gap-2 text-xs">
              {["Python", "DuckDB", "Modelagem preditiva", "Supabase", "Next.js", "Fantasy game"].map((t) => (
                <li key={t} className="rounded-full bg-indigo-700/60 px-3 py-1">{t}</li>
              ))}
            </ul>
            <p className="mt-6 text-sm font-semibold text-amber-400">Explorar o projeto →</p>
          </Link>
        </section>

        <section id="contato" className="rounded-2xl bg-white p-8 shadow-sm">
          <h2 className="text-2xl font-extrabold">Vamos conversar</h2>
          <p className="mt-2 text-slate-600">
            Tem um problema de dados, um painel que ninguém confia ou uma ideia de produto? Me chama.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <a href="https://www.linkedin.com/in/bruno-broetto-godinho" target="_blank" rel="noopener noreferrer"
               className="rounded-lg bg-indigo-700 px-5 py-2.5 font-semibold text-white hover:bg-indigo-600">
              LinkedIn
            </a>
            <a href="https://github.com/Broettogodinho" target="_blank" rel="noopener noreferrer"
               className="rounded-lg border border-slate-300 px-5 py-2.5 font-semibold hover:border-slate-500">
              GitHub
            </a>
          </div>
        </section>
      </div>
    </main>
  );
}
