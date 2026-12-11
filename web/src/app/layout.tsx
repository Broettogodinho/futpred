import type { Metadata } from "next";
import Link from "next/link";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "BBG Solutions — dados e tecnologia", template: "%s · BBG Solutions" },
  description: "Soluções em dados e tecnologia: análise, modelos preditivos, dashboards e produtos digitais.",
};

const NAV = [
  { href: "/#sobre", label: "Sobre" },
  { href: "/#servicos", label: "Serviços" },
  { href: "/#projetos", label: "Projetos" },
  { href: "/futpred", label: "futpred" },
];

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="pt-BR" className={`${geistSans.variable} ${geistMono.variable} h-full scroll-smooth antialiased`}>
      <body className="flex min-h-full flex-col bg-slate-50 text-slate-900">
        <header className="bg-slate-950 text-white">
          <nav className="mx-auto flex max-w-5xl items-center justify-between gap-6 px-4 py-3">
            <Link href="/" className="text-lg font-extrabold tracking-tight">
              BBG<span className="text-amber-400"> Solutions</span>
            </Link>
            <div className="flex gap-4 text-sm text-slate-300">
              {NAV.map((n) => (
                <Link key={n.href} href={n.href} className="hover:text-white">{n.label}</Link>
              ))}
            </div>
          </nav>
        </header>
        <div className="flex-1">{children}</div>
        <footer className="border-t border-slate-200 py-6 text-center text-xs text-slate-500">
          © 2026 BBG Solutions · bbgsolutions.com.br
        </footer>
      </body>
    </html>
  );
}
