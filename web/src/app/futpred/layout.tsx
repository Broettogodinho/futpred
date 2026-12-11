import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: { default: "futpred — análise de futebol", template: "%s · futpred" },
  description: "Classificações, desempenho de times e um modelo de previsão do Brasileirão, com dados desde 2016.",
};

const NAV = [
  { href: "/futpred", label: "Início" },
  { href: "/futpred/temporadas", label: "Temporadas" },
  { href: "/futpred/confronto", label: "Confronto" },
  { href: "/futpred/previsoes", label: "Modelo" },
  { href: "/futpred/sobre", label: "Sobre" },
];

export default function FutpredLayout({ children }: LayoutProps<"/futpred">) {
  return (
    <>
      <div className="bg-slate-900 text-white">
        <nav className="mx-auto flex max-w-5xl items-center gap-6 px-4 py-2">
          <Link href="/futpred" className="font-extrabold tracking-tight">
            fut<span className="text-amber-400">pred</span>
          </Link>
          <div className="flex gap-4 text-sm text-slate-300">
            {NAV.map((n) => (
              <Link key={n.href} href={n.href} className="hover:text-white">{n.label}</Link>
            ))}
          </div>
        </nav>
      </div>
      <main className="mx-auto w-full max-w-5xl px-4 py-8">{children}</main>
      <p className="pb-6 text-center text-xs text-slate-500">
        futpred · um projeto BBG Solutions · só análises derivadas são publicadas
      </p>
    </>
  );
}
