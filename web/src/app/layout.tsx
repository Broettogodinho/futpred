import type { Metadata } from "next";
import Link from "next/link";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "futpred — análise de futebol", template: "%s · futpred" },
  description: "Classificações, desempenho de times e um modelo de previsão do Brasileirão, com dados desde 2016.",
};

const NAV = [
  { href: "/", label: "Início" },
  { href: "/temporadas", label: "Temporadas" },
  { href: "/previsoes", label: "Modelo" },
  { href: "/sobre", label: "Sobre" },
];

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="pt-BR" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col bg-slate-50 text-slate-900">
        <header className="bg-slate-900 text-white">
          <nav className="mx-auto flex max-w-5xl items-center gap-6 px-4 py-3">
            <Link href="/" className="text-lg font-extrabold tracking-tight">
              fut<span className="text-amber-400">pred</span>
            </Link>
            <div className="flex gap-4 text-sm text-slate-300">
              {NAV.map((n) => (
                <Link key={n.href} href={n.href} className="hover:text-white">{n.label}</Link>
              ))}
            </div>
          </nav>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8">{children}</main>
        <footer className="border-t border-slate-200 py-6 text-center text-xs text-slate-500">
          futpred · projeto pessoal de análise de dados · só análises derivadas são publicadas
        </footer>
      </body>
    </html>
  );
}
