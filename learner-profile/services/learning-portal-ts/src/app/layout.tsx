import "./globals.css";
import Link from "next/link";
import AccessKeyGate from "./AccessKeyGate";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Team 1 · Student Learning Profile & Course Knowledge Base",
  description: "PALS T2I AI-Powered Personalised Tutoring Web Service — Sairam Team 1",
};

const NAV = [
  { href: "/", label: "Cohort Overview" },
  { href: "/onboarding", label: "Student Onboarding" },
  { href: "/students/STU-2026-042", label: "Student Journey (Arjun)" },
  { href: "/courses/CS301_WAD/dag", label: "Course DAG Studio" },
  { href: "/galaxy", label: "3D Galaxy" },
  { href: "/moonshot", label: "Moonshot Lab" },
  { href: "/agents/approvals", label: "AI HITL Approvals" },
  { href: "/integration/playground", label: "SVCE/KCG Playground" },
  { href: "/telemetry", label: "OTel & Replay" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen flex flex-col">
        <header className="bg-[#0F223A] text-white border-b-4 border-[#0F6A6B]">
          <div className="max-w-7xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-[11px] tracking-widest uppercase text-teal-300 font-semibold">
                PALS T2I · Team 1 (Sairam) · Hybrid Trellis + Rust PA-BKT
              </p>
              <h1 className="text-lg font-bold">
                Student Learning Profile &amp; Course Knowledge Base
              </h1>
            </div>
            <nav className="flex flex-wrap gap-2 text-xs">
              {NAV.map((n) => (
                <Link
                  key={n.href}
                  href={n.href}
                  className="px-3 py-1.5 rounded bg-white/10 hover:bg-[#0F6A6B] transition font-medium"
                >
                  {n.label}
                </Link>
              ))}
              <AccessKeyGate />
            </nav>
          </div>
        </header>
        <main className="flex-1 max-w-7xl w-full mx-auto px-4 py-6">{children}</main>
        <footer className="border-t border-[#D8D3C8] bg-[#F3EFE6] text-xs text-slate-600 py-3 px-4">
          <div className="max-w-7xl mx-auto flex justify-between">
            <span>Sri Sairam Engineering College · Balaharish S &amp; Pavithra M</span>
            <span>Integrated with SVCE (Team 2) &amp; KCG (Team 3)</span>
          </div>
        </footer>
      </body>
    </html>
  );
}
