"use client";

/**
 * Liste des destinataires e-mail programmés sur la page `/emails`.
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui fournit les données : `frontend/src/app/emails/page.tsx`.
 * - Ce qu'il affiche : chaque adresse inscrite, sa fréquence d'envoi, ses pièces
 *   jointes (PDF / Excel), la date du dernier envoi et le bouton pour la retirer.
 */

import { Mail, Trash2 } from "lucide-react";

import { useLanguage } from "@/lib/i18n";
import type { EmailScheduleItem } from "@/lib/types";

interface EmailSchedulesListProps {
  loading: boolean;
  schedules: EmailScheduleItem[];
  deletingId: string | null;
  frequencyLabels: Record<EmailScheduleItem["frequency"], string>;
  formatDate: (iso: string | null) => string;
  onDelete: (scheduleId: string) => void;
}

export function EmailSchedulesList({
  loading,
  schedules,
  deletingId,
  frequencyLabels,
  formatDate,
  onDelete,
}: EmailSchedulesListProps) {
  const { t } = useLanguage();

  return (
    <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
      <h2 className="font-serif text-xl font-semibold text-[#121215]">
        {t("Destinataires programmés", "Scheduled recipients")} ({schedules.length})
      </h2>

      {loading ? (
        <div className="mt-4 space-y-2.5">
          <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
          <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
        </div>
      ) : schedules.length === 0 ? (
        <div className="mt-4 rounded-xl border border-dashed border-[#D1D5DB] bg-[#FCFBFA] p-6 text-center text-xs text-[#6B7280]">
          <Mail className="mx-auto h-6 w-6 text-[#9CA3AF]" />
          <p className="mt-2">
            {t(
              "Aucun destinataire enregistré pour cette plateforme.",
              "No scheduled recipients for this platform."
            )}
          </p>
        </div>
      ) : (
        <ul className="mt-4 divide-y divide-[#F3F4F6]">
          {schedules.map((item) => (
            <li
              key={item.schedule_id}
              className="flex flex-wrap items-center justify-between gap-3 py-3.5"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-[#121215]">
                  {item.recipient_email}
                </p>
                <p className="mt-0.5 text-xs text-[#6B7280]">
                  {frequencyLabels[item.frequency]} ·{" "}
                  {t("Dernier envoi :", "Last sent:")}{" "}
                  {formatDate(item.last_sent_at_utc)}
                </p>
              </div>

              <div className="flex items-center gap-2">
                {item.include_pdf && (
                  <span className="rounded-md border border-[#E5E7EB] bg-[#F9FAFB] px-2 py-0.5 text-[11px] font-medium text-[#374151]">
                    PDF
                  </span>
                )}
                {item.include_excel && (
                  <span className="rounded-md border border-[#E5E7EB] bg-[#F9FAFB] px-2 py-0.5 text-[11px] font-medium text-[#374151]">
                    Excel
                  </span>
                )}
                <button
                  type="button"
                  disabled={deletingId === item.schedule_id}
                  onClick={() => onDelete(item.schedule_id)}
                  aria-label={`${t("Supprimer", "Delete")} ${item.recipient_email}`}
                  className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#E5E7EB] px-2.5 py-1.5 text-xs font-medium text-[#B10036] hover:bg-[#B10036]/5 disabled:opacity-50"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  <span>{t("Retirer", "Remove")}</span>
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
