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
      <main className="flex min-h-screen items-center justify-center bg-[#090B10] text-sm text-[#8B93A7]">
        Chargement...
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="rounded-2xl border border-white/[0.08] bg-[#11141C] p-8">
        <Trophy className="h-6 w-6 text-[#FB7185]" />
        <h1 className="mt-3 text-xl font-semibold text-white">
          Matchs à venir
        </h1>
        <p className="mt-2 max-w-xl text-sm text-[#8B93A7]">
          Cette page affichera tous les prochains matchs de foot et de basket
          avec leurs cotes pour préparer vos SMS ciblés. Envoyez votre maquette
          ou dites « go » pour l&apos;implémenter juste après la Vue d&apos;ensemble.
        </p>
      </div>
    </AppShell>
  );
}
