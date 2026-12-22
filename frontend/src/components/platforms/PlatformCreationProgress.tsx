"use client";

/**
 * Panneau latéral de suivi étape par étape lors de la création d'une plateforme (`/platforms`).
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui fournit les données : `frontend/src/app/platforms/page.tsx`.
 * - Ce qu'il affiche : chronomètre en direct, état de chaque étape interne (SQL, import CSV,
 *   entraînement ML, règle e-mail, synchro matchs) et bouton d'ouverture rapide de l'espace créé.
 */

import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Circle,
  Clock,
  Loader2,
} from "lucide-react";

import { useLanguage } from "@/lib/i18n";
import type { Tenant } from "@/lib/types";

export type StepStatus = "pending" | "running" | "done" | "error";

export interface SetupStep {
  id: string;
  label: string;
  status: StepStatus;
  detail?: string;
}

interface PlatformCreationProgressProps {
  elapsedSec: number;
  steps: SetupStep[];
  createdTenant: Tenant | null;
  onOpenPlatform: (tenant: Tenant) => void;
}

export function PlatformCreationProgress({
  elapsedSec,
  steps,
  createdTenant,
  onOpenPlatform,
}: PlatformCreationProgressProps) {
  const { t } = useLanguage();

  return (
    <aside className="xl:col-span-4 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-[0_1px_3px_rgba(18,18,21,0.04)] space-y-4">
      <div className="flex items-center justify-between gap-2 border-b border-[#E5E7EB] pb-3">
        <h3 className="text-sm font-bold text-[#121215]">
          {t("Suivi de configuration", "Provisioning status")}
        </h3>
        <span className="inline-flex items-center gap-1 rounded-full bg-[#F3F4F6] px-2.5 py-0.5 text-xs font-semibold text-[#121215] tabular-nums">
          <Clock className="h-3 w-3 text-[#B10036]" />
          {elapsedSec.toFixed(1)} s
        </span>
      </div>

      {steps.length === 0 ? (
        <p className="text-xs text-[#6B7280] leading-relaxed">
          {t(
            "Dès que vous cliquez sur « Créer la plateforme », chaque étape interne (base SQL, modèle ML, e-mail et cotes) s'affiche ici avec le temps écoulé.",
            "Once you click Create platform, every internal step (SQL workspace, ML model, email schedule, sports feed) appears here with live timing."
          )}
        </p>
      ) : (
        <ul className="space-y-3">
          {steps.map((step) => (
            <li
              key={step.id}
              className="flex items-start gap-2.5 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-3"
            >
              {step.status === "running" && (
                <Loader2 className="h-4 w-4 animate-spin text-[#B10036] shrink-0 mt-0.5" />
              )}
              {step.status === "done" && (
                <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
              )}
              {step.status === "error" && (
                <AlertTriangle className="h-4 w-4 text-[#B10036] shrink-0 mt-0.5" />
              )}
              {step.status === "pending" && (
                <Circle className="h-4 w-4 text-[#9CA3AF] shrink-0 mt-0.5" />
              )}
              <div className="min-w-0">
                <p className="text-xs font-semibold text-[#121215]">{step.label}</p>
                {step.detail && (
                  <p className="text-[11px] text-[#6B7280] mt-0.5 break-words">
                    {step.detail}
                  </p>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}

      {createdTenant && (
        <button
          type="button"
          onClick={() => onOpenPlatform(createdTenant)}
          className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#95002D] transition-colors cursor-pointer"
        >
          <span>
            {t(`Ouvrir « ${createdTenant.name} »`, `Open "${createdTenant.name}"`)}
          </span>
          <ArrowRight className="h-3.5 w-3.5" />
        </button>
      )}
    </aside>
  );
}
