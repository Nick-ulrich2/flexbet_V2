"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LogOut, Mail, Sparkles, TrendingDown } from "lucide-react";

import { ApiError, fetchWorkspaceContext, logoutSession } from "@/lib/api";
import { clearSession, getBrandLogoPath, readSession, type StoredSession } from "@/lib/session";
import type { WorkspaceContext } from "@/lib/types";

export default function DashboardStubPage() {
  const router = useRouter();
  const [session, setSession] = useState<StoredSession | null>(null);
  const [context, setContext] = useState<WorkspaceContext | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [loggingOut, setLoggingOut] = useState<boolean>(false);

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }

    let cancelled = false;
    async function load(activeSession: StoredSession) {
      try {
        const ws = await fetchWorkspaceContext(
          activeSession.tenant.slug,
          activeSession.token
        );
        if (!cancelled) {
          setSession(activeSession);
          setContext(ws);
        }
      } catch (err) {
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          clearSession();
          router.replace("/login");
          return;
        }
        if (!cancelled) {
          setSession(activeSession);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    void load(stored);

    return () => {
      cancelled = true;
    };
  }, [router]);

  async function handleLogout() {
    setLoggingOut(true);
    if (session?.token) {
      try {
        await logoutSession(session.token);
      } catch {
        // Proceed with local cleanup even if token already expired.
      }
    }
    clearSession();
    router.replace("/login");
  }

  if (!session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        Vérification de session...
      </main>
    );
  }

  const activeTenant = context?.tenant ?? session.tenant;
  const activeUser = context?.user ?? session.user;
  const counts = context?.counts;

  return (
    <div className="min-h-screen bg-[#FCFBFA] text-[#121215]">
      <header className="border-b border-[#E5E7EB] bg-white/80 backdrop-blur-sm">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-8">
          <div className="flex items-center gap-4">
            <Image
              src={getBrandLogoPath(activeTenant.slug)}
              alt={activeTenant.name}
              width={140}
              height={32}
              className="h-8 w-auto object-contain"
            />
            <span className="hidden sm:inline-flex items-center gap-2 rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-3 py-1 text-xs font-medium text-[#374151]">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: activeTenant.primary_color }}
              />
              {activeTenant.name} · {activeTenant.currency}
            </span>
          </div>

          <div className="flex items-center gap-4">
            <div className="text-right">
              <p className="text-xs font-semibold text-[#121215]">
                {activeUser.full_name}
              </p>
              <p className="text-[11px] text-[#6B7280]">{activeUser.role}</p>
            </div>
            <button
              type="button"
              onClick={() => void handleLogout()}
              disabled={loggingOut}
              className="inline-flex items-center gap-2 rounded-xl border border-[#E5E7EB] bg-white px-3.5 py-2 text-xs font-medium text-[#121215] transition-colors hover:border-[#B10036]/40 hover:text-[#B10036] disabled:opacity-60"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span>{loggingOut ? "Déconnexion..." : "Déconnexion"}</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-10 sm:px-8">
        <div className="mb-8">
          <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-[#B10036]">
            Session active vérifiée
          </p>
          <h1 className="mt-1 font-serif text-3xl font-semibold text-[#121215]">
            Espace {activeTenant.name}
          </h1>
          <p className="mt-2 text-sm text-[#6B7280]">
            Connexion réussie sur l&apos;API FastAPI. Cette page d&apos;accueil recevra les
            écrans 2, 3 et 4 dès validation de vos maquettes.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="rounded-2xl border border-[#E5E7EB] bg-white p-6">
            <p className="text-xs font-medium text-[#6B7280]">Événements joueurs</p>
            <p className="mt-2 font-serif text-3xl font-semibold text-[#121215]">
              {loading ? "..." : (counts?.player_events ?? 0).toLocaleString("fr-FR")}
            </p>
            <p className="mt-1 text-xs text-[#9CA3AF]">Base isolée pour cette marque</p>
          </div>

          <div className="rounded-2xl border border-[#E5E7EB] bg-white p-6">
            <p className="text-xs font-medium text-[#6B7280]">Matchs &amp; cotes actifs</p>
            <p className="mt-2 font-serif text-3xl font-semibold text-[#121215]">
              {loading ? "..." : (counts?.matches ?? 0).toLocaleString("fr-FR")}
            </p>
            <p className="mt-1 text-xs text-[#9CA3AF]">Flux légal The Odds API</p>
          </div>

          <div className="rounded-2xl border border-[#E5E7EB] bg-white p-6">
            <p className="text-xs font-medium text-[#6B7280]">Promotions actives</p>
            <p className="mt-2 font-serif text-3xl font-semibold text-[#121215]">
              {loading ? "..." : (counts?.promotions ?? 0).toLocaleString("fr-FR")}
            </p>
            <p className="mt-1 text-xs text-[#9CA3AF]">Offres rattachées à la marque</p>
          </div>
        </div>

        <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-3">
          <div className="rounded-2xl border border-dashed border-[#D1D5DB] bg-white/60 p-6">
            <TrendingDown className="h-5 w-5 text-[#B10036]" />
            <h2 className="mt-3 text-sm font-semibold text-[#121215]">
              Écran 2 · Dashboard ML Churn
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              En attente de votre référence visuelle : KPIs USD, top cibles à risque et
              démonstrateur temporel 21j → 21j.
            </p>
          </div>

          <div className="rounded-2xl border border-dashed border-[#D1D5DB] bg-white/60 p-6">
            <Sparkles className="h-5 w-5 text-[#B10036]" />
            <h2 className="mt-3 text-sm font-semibold text-[#121215]">
              Écran 3 · IA Stratège &amp; SMS
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              En attente de votre référence visuelle : cahier de charges Gemini, éditeur
              SMS GSM et exports PDF / Excel.
            </p>
          </div>

          <div className="rounded-2xl border border-dashed border-[#D1D5DB] bg-white/60 p-6">
            <Mail className="h-5 w-5 text-[#B10036]" />
            <h2 className="mt-3 text-sm font-semibold text-[#121215]">
              Écran 4 · E-mails Automatiques
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              En attente de votre référence visuelle : destinataires, fréquence et envoi
              test immédiat.
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}
