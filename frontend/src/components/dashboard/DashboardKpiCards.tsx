"use client";

import { useLanguage } from "@/lib/i18n";

export type ListCategory = "regular" | "moderate" | "urgent" | "never_contact";

interface DashboardKpiCardsProps {
  totalPlayers: number;
  stableCount: number;
  category: ListCategory;
  counts: {
    regular: number;
    moderate: number;
    urgent: number;
    neverContact: number;
  };
  formatCount: (value: number) => string;
  formatPct: (part: number, total: number) => string;
  onSelectCategory: (cat: ListCategory) => void;
}

/**
 * Les 4 cartes de synthèse cliquables en haut du tableau de bord (`/dashboard`).
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui fournit les données : `frontend/src/app/dashboard/page.tsx`.
 * - D'où viennent les chiffres ? De `GET /api/v1/workspace/{slug}/churn/summary` et
 *   des compteurs renvoyés par `GET /api/v1/workspace/{slug}/churn/targets`.
 * - Effet du clic : change la catégorie active dans le tableau juste en dessous
 *   (`regular`, `moderate`, `urgent` ou `never_contact`).
 */
export function DashboardKpiCards({
  totalPlayers,
  stableCount,
  category,
  counts,
  formatCount,
  formatPct,
  onSelectCategory,
}: DashboardKpiCardsProps) {
  const { t } = useLanguage();

  return (
    <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <button
        type="button"
        onClick={() => onSelectCategory("regular")}
        className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
          category === "regular"
            ? "border-emerald-600 ring-1 ring-emerald-600/15"
            : "border-[#E5E7EB] hover:border-[#D1D5DB]"
        }`}
      >
        <p className="text-xs font-medium text-[#6B7280]">
          {t("Total des joueurs", "Total players")}
        </p>
        <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#121215] tabular-nums">
          {formatCount(totalPlayers)}
        </p>
        <p className="mt-2 text-xs text-emerald-700">
          {t(
            `dont ${formatCount(counts.regular || stableCount)} joueurs réguliers stables`,
            `including ${formatCount(counts.regular || stableCount)} stable regular players`
          )}
        </p>
      </button>

      <button
        type="button"
        onClick={() => onSelectCategory("moderate")}
        className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
          category === "moderate"
            ? "border-[#121215] ring-1 ring-[#121215]/10"
            : "border-[#E5E7EB] hover:border-[#D1D5DB]"
        }`}
      >
        <p className="text-xs font-medium text-[#6B7280]">
          {t("À surveiller (risque modéré)", "To monitor (moderate risk)")}
        </p>
        <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#121215] tabular-nums">
          {formatCount(counts.moderate)}
        </p>
        <p className="mt-2 text-xs font-medium text-amber-700">
          {formatPct(counts.moderate, totalPlayers)} ·{" "}
          {t("Prévention douce", "Early retention")}
        </p>
      </button>

      <button
        type="button"
        onClick={() => onSelectCategory("urgent")}
        className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
          category === "urgent"
            ? "border-[#B10036] ring-1 ring-[#B10036]/15"
            : "border-[#E5E7EB] hover:border-[#D1D5DB]"
        }`}
      >
        <p className="text-xs font-medium text-[#6B7280]">
          {t("Départs urgents", "Urgent departures")}
        </p>
        <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#B10036] tabular-nums">
          {formatCount(counts.urgent)}
        </p>
        <p className="mt-2 text-xs font-medium text-[#B10036]">
          {formatPct(counts.urgent, totalPlayers)} ·{" "}
          {t("Action rapide", "Priority action")}
        </p>
      </button>

      <button
        type="button"
        onClick={() => onSelectCategory("never_contact")}
        className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
          category === "never_contact"
            ? "border-[#121215] ring-1 ring-[#121215]/10"
            : "border-[#E5E7EB] hover:border-[#D1D5DB]"
        }`}
      >
        <p className="text-xs font-medium text-[#6B7280]">
          {t("À ne jamais contacter", "Do not contact")}
        </p>
        <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#374151] tabular-nums">
          {formatCount(counts.neverContact)}
        </p>
        <p className="mt-2 text-xs font-medium text-[#6B7280]">
          {formatPct(counts.neverContact, totalPlayers)} ·{" "}
          {t("Bloqués Jeu Responsable", "Responsible Gaming block")}
        </p>
      </button>
    </div>
  );
}
