"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Mail } from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import { readSession, type StoredSession } from "@/lib/session";

export default function EmailsPlaceholderPage() {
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
        <Mail className="h-6 w-6 text-[#FB7185]" />
        <h1 className="mt-3 text-xl font-semibold text-white">
          Rapports e-mail automatiques
        </h1>
        <p className="mt-2 max-w-xl text-sm text-[#8B93A7]">
          Cette page permettra de choisir la fréquence d&apos;envoi (chaque jour,
          chaque semaine ou chaque mois) et les adresses qui reçoivent le PDF et
          l&apos;Excel.
        </p>
      </div>
    </AppShell>
  );
}
