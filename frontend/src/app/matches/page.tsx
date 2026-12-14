"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Trophy } from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import { readSession, type StoredSession } from "@/lib/session";

export default function MatchesPlaceholderPage() {
  const router = useRouter();
  const [session, setSession] = useState<StoredSession | null>(null);

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }
    const timer = window.setTimeout(() => setSession(stored), 0);
    return () => window.clearTimeout(timer);
  }, [router]);

  if (!session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        Chargement...
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="rounded-2xl border border-[#E5E7EB] bg-white p-8 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
        <Trophy className="h-6 w-6 text-[#B10036]" />
        <h1 className="mt-3 font-serif text-2xl font-semibold text-[#121215]">
          Matchs à venir
        </h1>
        <p className="mt-2 max-w-xl text-sm text-[#6B7280]">
          Cette page affichera tous les prochains matchs de foot et de basket
          avec leurs cotes pour préparer vos SMS ciblés. Envoyez votre maquette
          ou dites « go » pour l&apos;implémenter juste après la Vue d&apos;ensemble.
        </p>
      </div>
    </AppShell>
  );
}
