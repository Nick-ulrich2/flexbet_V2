"use client";

import {
  Check,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingUp,
  Trophy,
  Wallet,
} from "lucide-react";

import { useLanguage } from "@/lib/i18n";
import type { CampaignItem } from "@/lib/types";

export type PlanTab = "strategy" | "team" | "security";

interface CampaignActionPlanTabsProps {
  campaign: CampaignItem;
  planTab: PlanTab;
  formatDateTime: (iso: string | null | undefined) => string;
  onChangePlanTab: (tab: PlanTab) => void;
}

/**
 * Colonne droite de la page `/campaigns` : plan d'action IA rangé en 3 onglets.
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui fournit les données : `frontend/src/app/campaigns/page.tsx`.
 * - D'où vient le contenu ? Du champ `brief` enregistré en base SQL (`campaigns`) après
 *   génération par Google Gemini (`app/services/strategy_service.py`).
 * - Les 3 onglets : Objectif & Matchs, Étapes équipe (checklist CRM) et Sécurité & Paiements.
 */
export function CampaignActionPlanTabs({
  campaign,
  planTab,
  formatDateTime,
  onChangePlanTab,
}: CampaignActionPlanTabsProps) {
  const { t } = useLanguage();

  return (
    <section className="lg:col-span-7 rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      <div className="border-b border-slate-200 bg-slate-50/70 px-4 pt-3 flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => onChangePlanTab("strategy")}
          className={`inline-flex items-center gap-1.5 rounded-t-xl px-3.5 py-2.5 text-xs font-semibold border-b-2 transition-colors ${
            planTab === "strategy"
              ? "border-[#DC2626] bg-white text-slate-900"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Trophy className="h-3.5 w-3.5" />
          {t("Objectif & Matchs", "Objective & Matches")}
        </button>

        <button
          type="button"
          onClick={() => onChangePlanTab("team")}
          className={`inline-flex items-center gap-1.5 rounded-t-xl px-3.5 py-2.5 text-xs font-semibold border-b-2 transition-colors ${
            planTab === "team"
              ? "border-[#DC2626] bg-white text-slate-900"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Target className="h-3.5 w-3.5" />
          {t("Étapes équipe", "Team Steps")}
        </button>

        <button
          type="button"
          onClick={() => onChangePlanTab("security")}
          className={`inline-flex items-center gap-1.5 rounded-t-xl px-3.5 py-2.5 text-xs font-semibold border-b-2 transition-colors ${
            planTab === "security"
              ? "border-[#DC2626] bg-white text-slate-900"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <ShieldCheck className="h-3.5 w-3.5" />
          {t("Sécurité & Paiements", "Safety & Payments")}
        </button>
      </div>

      <div className="p-5 sm:p-6 space-y-6">
        {planTab === "strategy" && (
          <>
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                {t("Objectif stratégique", "Strategic objective")}
              </h3>
              <p className="text-sm text-slate-700 leading-relaxed bg-[#FCFBFA] rounded-xl border border-slate-200/80 p-3.5">
                {campaign.brief.campaign_objective}
              </p>
            </div>

            {campaign.brief.mechanics?.length > 0 && (
              <div>
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                  {t("Mécaniques recommandées", "Recommended mechanics")}
                </h3>
                <ul className="space-y-2">
                  {campaign.brief.mechanics.map((item, idx) => (
                    <li
                      key={idx}
                      className="flex items-start gap-2.5 text-sm text-slate-700"
                    >
                      <Sparkles className="h-4 w-4 text-[#DC2626] shrink-0 mt-0.5" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2.5">
                {t("Affiches sportives sélectionnées", "Featured sports matches")}
              </h3>
              <div className="grid grid-cols-1 gap-3">
                {campaign.brief.featured_matches.map((fm, idx) => (
                  <div
                    key={idx}
                    className="rounded-xl border border-slate-200 bg-[#FCFBFA] p-3.5 space-y-1.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-sm font-bold text-slate-900">
                        {fm.match_label}
                      </span>
                      <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                        {fm.competition}
                      </span>
                    </div>
                    <p className="text-xs text-slate-600">
                      <span className="font-semibold text-slate-700">
                        {t("Angle :", "Angle:")}
                      </span>{" "}
                      {fm.suggested_odds_angle} ·{" "}
                      <span className="text-slate-500">
                        {formatDateTime(fm.kickoff_time_utc)}
                      </span>
                    </p>
                    <p className="text-xs text-slate-500 italic">{fm.campaign_hook}</p>
                  </div>
                ))}
              </div>
            </div>
          </>
        )}

        {planTab === "team" && (
          <>
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-3">
                {t("Plan d'action opérationnel (CRM)", "Operational CRM checklist")}
              </h3>
              <ol className="space-y-2.5">
                {campaign.brief.operational_instructions.map((step, idx) => (
                  <li
                    key={idx}
                    className="flex items-start gap-3 rounded-xl border border-slate-200 bg-[#FCFBFA] p-3 text-sm text-slate-700"
                  >
                    <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
                      {idx + 1}
                    </span>
                    <span className="leading-relaxed">{step}</span>
                  </li>
                ))}
              </ol>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2">
              <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-600">
                <TrendingUp className="h-4 w-4 text-[#DC2626]" />
                {t("Indicateurs de suivi (KPIs)", "Success KPIs")}
              </div>
              <p className="text-sm font-semibold text-slate-900">
                {campaign.brief.kpis.primary_metric}{" "}
                <span className="font-normal text-slate-500">
                  ({t("Horizon", "Horizon")}: {campaign.brief.kpis.target_horizon_days}{" "}
                  {t("jours", "days")})
                </span>
              </p>
              {campaign.brief.kpis.success_criteria?.length > 0 && (
                <ul className="space-y-1 pt-1">
                  {campaign.brief.kpis.success_criteria.map((crit, idx) => (
                    <li
                      key={idx}
                      className="text-xs text-slate-600 flex items-center gap-2"
                    >
                      <Check className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                      <span>{crit}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </>
        )}

        {planTab === "security" && (
          <>
            <div>
              <h3 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                {t(
                  "Conformité Jeu Responsable (Hors RG)",
                  "Responsible Gambling & Guardrails"
                )}
              </h3>
              <ul className="space-y-2">
                {campaign.brief.compliance_guardrails.map((rule, idx) => (
                  <li
                    key={idx}
                    className="rounded-xl border border-emerald-200/80 bg-emerald-50/50 p-3 text-sm text-slate-700"
                  >
                    {rule}
                  </li>
                ))}
              </ul>
            </div>

            <div>
              <h3 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">
                <Wallet className="h-4 w-4 text-[#DC2626]" />
                {t("Intégration paiements locaux", "Local payment integration")}
              </h3>
              <ul className="space-y-2">
                {campaign.brief.local_payment_integration.map((pay, idx) => (
                  <li
                    key={idx}
                    className="rounded-xl border border-slate-200 bg-[#FCFBFA] p-3 text-sm text-slate-700"
                  >
                    {pay}
                  </li>
                ))}
              </ul>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
