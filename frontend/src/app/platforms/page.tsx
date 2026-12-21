"use client";

/**
 * CONTEXTE DE LA PAGE `/platforms` (Admin Groupe uniquement) :
 * - Ce que fait l'administrateur : crée une nouvelle plateforme en une seule fois
 *   (infos marque, compte manager, import CSV initial, entraînement ML, règle e-mail
 *   et première synchro matchs) avec suivi d'avancement étape par étape.
 * - Routes backend appelées : `POST /api/v1/tenants`, puis `/players/import`,
 *   `/churn/train`, `/email-schedules` et `/scrape`.
 * - Si l'accès est bloqué, vérifier que l'utilisateur connecté a le rôle `group_admin`.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Circle,
  Clock,
  Loader2,
  Mail,
  Plus,
  ShieldAlert,
  Sparkles,
  Trophy,
  Upload,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  createEmailSchedule,
  createTenant,
  fetchTenants,
  importPlayersCsv,
  refreshSportsFeed,
  trainChurnModel,
} from "@/lib/api";
import { useLanguage } from "@/lib/i18n";
import { readSession, saveSession, type StoredSession } from "@/lib/session";
import { getCache, invalidateCache, setCache } from "@/lib/swrCache";
import type { Tenant } from "@/lib/types";

type StepStatus = "pending" | "running" | "done" | "error";

interface SetupStep {
  id: string;
  label: string;
  status: StepStatus;
  detail?: string;
}

function slugifyBrand(input: string): string {
  return input
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 30);
}

export default function PlatformsPage() {
  const router = useRouter();
  const { t } = useLanguage();

  const [session, setSession] = useState<StoredSession | null>(null);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [loading, setLoading] = useState<boolean>(true);

  // Formulaire de création
  const [name, setName] = useState<string>("");
  const [slug, setSlug] = useState<string>("");
  const [slugTouched, setSlugTouched] = useState<boolean>(false);
  const [domain, setDomain] = useState<string>("");
  const [countryCode, setCountryCode] = useState<string>("CM");
  const [currency, setCurrency] = useState<string>("USD");
  const [primaryColor, setPrimaryColor] = useState<string>("#B10036");
  const [paymentMethodsText, setPaymentMethodsText] = useState<string>(
    "Mobile Money, Visa/Mastercard"
  );

  // Compte manager optionnel
  const [managerEmail, setManagerEmail] = useState<string>("");
  const [managerFullName, setManagerFullName] = useState<string>("");
  const [managerPassword, setManagerPassword] = useState<string>("");

  // Configuration automatique initiale
  const [csvFileName, setCsvFileName] = useState<string>("");
  const [csvContent, setCsvContent] = useState<string>("");
  const [alertEmail, setAlertEmail] = useState<string>("");
  const [alertFrequency, setAlertFrequency] = useState<
    "daily" | "weekly" | "monthly"
  >("daily");
  const [syncMatches, setSyncMatches] = useState<boolean>(true);

  const [creating, setCreating] = useState<boolean>(false);
  const [elapsedSec, setElapsedSec] = useState<number>(0);
  const [steps, setSteps] = useState<SetupStep[]>([]);
  const [createdTenant, setCreatedTenant] = useState<Tenant | null>(null);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }

    let cancelled = false;

    async function loadPlatforms() {
      if (!stored) return;
      await Promise.resolve();
      const cached = getCache<Tenant[]>("tenants:list");
      if (cached && !cancelled) {
        setSession(stored);
        setTenants(cached);
        setLoading(false);
      }
      try {
        const list = await fetchTenants();
        setCache("tenants:list", list);
        if (cancelled) return;
        setSession(stored);
        setTenants(list);
      } catch (err) {
        if (cancelled) return;
        setSession(stored);
        if (!cached) {
          setFeedback({
            type: "error",
            text:
              err instanceof Error
                ? err.message
                : t(
                    "Impossible de charger la liste des plateformes.",
                    "Unable to load platforms list."
                  ),
          });
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadPlatforms();
    return () => {
      cancelled = true;
    };
  }, [router, t]);

  const handleNameChange = (value: string) => {
    setName(value);
    if (!slugTouched) {
      const autoSlug = slugifyBrand(value);
      setSlug(autoSlug);
      setDomain(autoSlug ? `${autoSlug}.koraiq.local` : "");
    }
  };

  const handleCsvChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) {
      setCsvFileName("");
      setCsvContent("");
      return;
    }
    try {
      const text = await file.text();
      setCsvFileName(file.name);
      setCsvContent(text);
    } catch {
      setFeedback({
        type: "error",
        text: t(
          "Impossible de lire le fichier CSV sélectionné.",
          "Unable to read selected CSV file."
        ),
      });
    }
  };

  const handleSwitchPlatform = (target: Tenant) => {
    const current = readSession();
    if (!current) return;
    saveSession(
      {
        token: current.token,
        user: { ...current.user, tenant_slug: target.slug },
        tenant: target,
        rememberMe: current.rememberMe,
      },
      current.rememberMe
    );
    router.push("/dashboard");
  };

  const updateStep = (
    id: string,
    status: StepStatus,
    detail?: string
  ) => {
    setSteps((prev) =>
      prev.map((s) => (s.id === id ? { ...s, status, detail } : s))
    );
  };

  const handleCreatePlatform = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!session || creating) return;

    const cleanName = name.trim();
    const cleanSlug = (slug.trim() || slugifyBrand(cleanName)).toLowerCase();
    const cleanDomain = (domain.trim() || `${cleanSlug}.koraiq.local`).toLowerCase();

    if (cleanName.length < 2 || cleanSlug.length < 2) {
      setFeedback({
        type: "error",
        text: t(
          "Entrez un nom et un identifiant (slug) valides (min. 2 caractères).",
          "Enter a valid platform name and slug (min. 2 characters)."
        ),
      });
      return;
    }

    if (managerEmail.trim() && managerPassword.trim().length < 8) {
      setFeedback({
        type: "error",
        text: t(
          "Le mot de passe du manager doit contenir au moins 8 caractères.",
          "Manager password must contain at least 8 characters."
        ),
      });
      return;
    }

    const planned: SetupStep[] = [
      {
        id: "tenant",
        label: t(
          "Création de la plateforme & accès",
          "Creating platform & workspace"
        ),
        status: "running",
      },
    ];
    if (csvContent.trim()) {
      planned.push({
        id: "ml",
        label: t(
          "Import CSV joueurs & entraînement ML",
          "CSV player import & ML training"
        ),
        status: "pending",
      });
    }
    if (alertEmail.trim()) {
      planned.push({
        id: "email",
        label: t(
          "Configuration de l'alerte e-mail",
          "Configuring automated email alert"
        ),
        status: "pending",
      });
    }
    if (syncMatches) {
      planned.push({
        id: "matches",
        label: t(
          "Synchronisation des matchs (The Odds API)",
          "Syncing sports matches (The Odds API)"
        ),
        status: "pending",
      });
    }

    setSteps(planned);
    setCreating(true);
    setCreatedTenant(null);
    setFeedback(null);
    setElapsedSec(0);

    const startedAt = Date.now();
    const timer = window.setInterval(() => {
      setElapsedSec(Number(((Date.now() - startedAt) / 1000).toFixed(1)));
    }, 100);

    const paymentMethods = paymentMethodsText
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);

    try {
      const created = await createTenant(session.token, {
        slug: cleanSlug,
        name: cleanName,
        domain: cleanDomain,
        country_code: countryCode.trim().toUpperCase() || "CM",
        currency: currency.trim().toUpperCase() || "USD",
        primary_color: primaryColor,
        payment_methods: paymentMethods,
        manager_email: managerEmail.trim() || undefined,
        manager_password: managerEmail.trim() ? managerPassword : undefined,
        manager_full_name: managerFullName.trim() || undefined,
      });

      updateStep("tenant", "done", `${created.name} (${created.slug})`);

      if (csvContent.trim()) {
        updateStep("ml", "running");
        try {
          const impRes = await importPlayersCsv(
            created.slug,
            session.token,
            csvContent
          );
          const trainRes = await trainChurnModel(created.slug, session.token);
          updateStep(
            "ml",
            "done",
            `${impRes.unique_profiles} ${t("joueurs ·", "players ·")} ${trainRes.model_family}`
          );
        } catch (err) {
          updateStep(
            "ml",
            "error",
            err instanceof Error ? err.message : t("Échec import/ML", "Import/ML failed")
          );
        }
      }

      if (alertEmail.trim()) {
        updateStep("email", "running");
        try {
          await createEmailSchedule(created.slug, session.token, {
            recipient_email: alertEmail.trim(),
            frequency: alertFrequency,
            include_pdf: true,
            include_excel: true,
          });
          updateStep("email", "done", `${alertEmail.trim()} (${alertFrequency})`);
        } catch (err) {
          updateStep(
            "email",
            "error",
            err instanceof Error ? err.message : t("Échec planification", "Schedule failed")
          );
        }
      }

      if (syncMatches) {
        updateStep("matches", "running");
        try {
          const syncRes = await refreshSportsFeed(created.slug, session.token, "fast");
          updateStep(
            "matches",
            "done",
            `${syncRes.stored_counts.matches} ${t("matchs", "matches")}`
          );
        } catch (err) {
          updateStep(
            "matches",
            "error",
            err instanceof Error ? err.message : t("Synchro différée", "Sync deferred")
          );
        }
      }

      invalidateCache("tenants:list");
      const updatedTenants = await fetchTenants();
      setCache("tenants:list", updatedTenants);
      setTenants(updatedTenants);
      setCreatedTenant(created);
      setElapsedSec(Number(((Date.now() - startedAt) / 1000).toFixed(1)));
      setFeedback({
        type: "success",
        text: t(
          `Plateforme «${created.name}» créée en ${((Date.now() - startedAt) / 1000).toFixed(1)} s.`,
          `Platform "${created.name}" created in ${((Date.now() - startedAt) / 1000).toFixed(1)}s.`
        ),
      });

      // Réinitialisation douce du formulaire
      setName("");
      setSlug("");
      setSlugTouched(false);
      setDomain("");
      setManagerEmail("");
      setManagerFullName("");
      setManagerPassword("");
      setCsvFileName("");
      setCsvContent("");
      setAlertEmail("");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : t("Erreur lors de la création de la plateforme.", "Failed to create platform.");
      updateStep("tenant", "error", msg);
      setFeedback({ type: "error", text: msg });
    } finally {
      window.clearInterval(timer);
      setCreating(false);
    }
  };

  if (loading || !session) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#FCFBFA] text-slate-600 text-sm">
        <Loader2 className="h-5 w-5 animate-spin mr-2 text-[#B10036]" />
        {t("Chargement des plateformes...", "Loading platforms...")}
      </div>
    );
  }

  if (session.user.role !== "group_admin") {
    return (
      <AppShell tenant={session.tenant} user={session.user} token={session.token}>
        <div className="rounded-2xl border border-amber-200 bg-white p-8 text-center space-y-3 shadow-xs">
          <ShieldAlert className="h-8 w-8 mx-auto text-[#B10036]" />
          <h1 className="font-serif text-2xl font-semibold text-[#121215]">
            {t("Accès réservé à l'Administrateur Groupe", "Group Administrator access only")}
          </h1>
          <p className="text-sm text-[#6B7280] max-w-lg mx-auto">
            {t(
              "Seul l'administrateur du groupe peut créer et configurer de nouvelles plateformes.",
              "Only the group administrator can create and configure new brands."
            )}
          </p>
          <Link
            href="/dashboard"
            className="inline-flex items-center gap-2 rounded-xl bg-[#121215] px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#27272A]"
          >
            {t("Retour au tableau de bord", "Back to overview")}
          </Link>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="w-full space-y-7">
        {/* En-tête */}
        <header className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-[#E5E7EB] pb-4">
          <div>
            <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
              {t("Gestion des plateformes", "Platform Management")}
            </h1>
            <p className="mt-1 text-sm text-[#6B7280]">
              {t(
                "Ajoutez une nouvelle enseigne avec son manager, son dataset initial, ses alertes e-mail et le flux matchs.",
                "Onboard a new brand with its manager account, initial player CSV, email alerts, and sports feed."
              )}
            </p>
          </div>
          <span className="inline-flex items-center gap-2 self-start sm:self-auto rounded-full border border-[#E5E7EB] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#121215]">
            <Building2 className="h-3.5 w-3.5 text-[#B10036]" />
            {tenants.length} {t("plateformes actives", "active platforms")}
          </span>
        </header>

        {feedback && (
          <div
            role="status"
            className={`rounded-xl border px-4 py-3 text-xs sm:text-sm flex items-center justify-between gap-3 ${
              feedback.type === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-[#B10036]/25 bg-[#B10036]/5 text-[#881337]"
            }`}
          >
            <div className="flex items-center gap-2.5">
              {feedback.type === "success" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0 text-[#B10036]" />
              )}
              <span>{feedback.text}</span>
            </div>
            <button
              type="button"
              onClick={() => setFeedback(null)}
              className="text-xs font-semibold underline shrink-0"
            >
              {t("Fermer", "Close")}
            </button>
          </div>
        )}

        {/* Grille existante des plateformes */}
        <section className="space-y-3">
          <h2 className="text-xs font-bold uppercase tracking-wider text-[#6B7280]">
            {t("Enseignes configurées", "Configured brands")}
          </h2>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {tenants.map((item) => {
              const isCurrent = item.slug === session.tenant.slug;
              return (
                <div
                  key={item.id}
                  className={`rounded-2xl border bg-white p-4 shadow-[0_1px_3px_rgba(18,18,21,0.04)] flex flex-col justify-between gap-3 ${
                    isCurrent ? "border-[#B10036]" : "border-[#E5E7EB]"
                  }`}
                >
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span
                          className="h-3 w-3 shrink-0 rounded-full"
                          style={{ backgroundColor: item.primary_color }}
                        />
                        <h3 className="text-sm font-bold text-[#121215] truncate">
                          {item.name}
                        </h3>
                      </div>
                      <span className="rounded-full bg-[#F3F4F6] px-2 py-0.5 text-[11px] font-semibold text-[#374151]">
                        {item.currency} · {item.country_code}
                      </span>
                    </div>
                    <p className="text-xs text-[#6B7280] truncate">
                      {item.slug} · {item.domain}
                    </p>
                    {item.payment_methods.length > 0 && (
                      <p className="text-[11px] text-[#4B5563] truncate">
                        {item.payment_methods.join(" · ")}
                      </p>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() => handleSwitchPlatform(item)}
                    className={`w-full inline-flex items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold transition-colors cursor-pointer ${
                      isCurrent
                        ? "bg-[#B10036]/10 text-[#B10036]"
                        : "bg-[#121215] text-white hover:bg-[#27272A]"
                    }`}
                  >
                    <span>
                      {isCurrent
                        ? t("Ouvrir cette plateforme", "Open this platform")
                        : t("Basculer sur cette marque", "Switch to this brand")}
                    </span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        </section>

        {/* Création guidée d'une nouvelle plateforme */}
        <section className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
          <form
            onSubmit={handleCreatePlatform}
            className="xl:col-span-8 rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)] space-y-6"
          >
            <div className="flex items-center gap-2.5 border-b border-[#E5E7EB] pb-3.5">
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-[#B10036]/10 text-[#B10036]">
                <Plus className="h-4 w-4" />
              </span>
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  {t("Créer une nouvelle plateforme", "Create a new platform")}
                </h2>
                <p className="text-xs text-[#6B7280]">
                  {t(
                    "Remplissez l'identité, le dataset de base et l'alerte souhaitée : tout se configure en une action.",
                    "Fill brand identity, optional initial CSV and alert settings to provision everything in one run."
                  )}
                </p>
              </div>
            </div>

            {/* 1. Identité */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label
                  htmlFor="plat-name"
                  className="block text-xs font-semibold text-[#1F2937] mb-1.5"
                >
                  {t("Nom de la plateforme *", "Platform name *")}
                </label>
                <input
                  id="plat-name"
                  type="text"
                  required
                  value={name}
                  onChange={(e) => handleNameChange(e.target.value)}
                  placeholder={t("Ex : BetCam Cameroun", "e.g. BetCam Cameroon")}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="plat-slug"
                  className="block text-xs font-semibold text-[#1F2937] mb-1.5"
                >
                  {t("Identifiant technique (slug) *", "Technical slug *")}
                </label>
                <input
                  id="plat-slug"
                  type="text"
                  required
                  value={slug}
                  onChange={(e) => {
                    setSlugTouched(true);
                    setSlug(e.target.value.toLowerCase());
                  }}
                  placeholder="betcam-cm"
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="plat-domain"
                  className="block text-xs font-semibold text-[#1F2937] mb-1.5"
                >
                  {t("Domaine *", "Domain *")}
                </label>
                <input
                  id="plat-domain"
                  type="text"
                  required
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                  placeholder="betcam.koraiq.ai"
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-3 gap-2.5">
                <div>
                  <label
                    htmlFor="plat-country"
                    className="block text-xs font-semibold text-[#1F2937] mb-1.5"
                  >
                    {t("Pays", "Country")}
                  </label>
                  <input
                    id="plat-country"
                    type="text"
                    maxLength={2}
                    value={countryCode}
                    onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3 py-2.5 text-sm text-[#121215] uppercase focus:border-[#B10036] focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="plat-currency"
                    className="block text-xs font-semibold text-[#1F2937] mb-1.5"
                  >
                    {t("Devise", "Currency")}
                  </label>
                  <input
                    id="plat-currency"
                    type="text"
                    maxLength={5}
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3 py-2.5 text-sm text-[#121215] uppercase focus:border-[#B10036] focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="plat-color"
                    className="block text-xs font-semibold text-[#1F2937] mb-1.5"
                  >
                    {t("Couleur", "Color")}
                  </label>
                  <input
                    id="plat-color"
                    type="color"
                    value={primaryColor}
                    onChange={(e) => setPrimaryColor(e.target.value)}
                    className="h-[42px] w-full cursor-pointer rounded-xl border border-[#D1D5DB] bg-white p-1"
                  />
                </div>
              </div>
            </div>

            <div>
              <label
                htmlFor="plat-payments"
                className="block text-xs font-semibold text-[#1F2937] mb-1.5"
              >
                {t(
                  "Moyens de paiement locaux (séparés par des virgules)",
                  "Local payment methods (comma-separated)"
                )}
              </label>
              <input
                id="plat-payments"
                type="text"
                value={paymentMethodsText}
                onChange={(e) => setPaymentMethodsText(e.target.value)}
                className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
              />
            </div>

            {/* 2. Compte Responsable Marketing optionnel */}
            <div className="rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-4 space-y-3">
              <p className="text-xs font-bold text-[#121215]">
                {t(
                  "Compte Responsable Marketing (optionnel — pour connexion directe sur /login)",
                  "Marketing Manager account (optional — allows immediate sign-in on /login)"
                )}
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <input
                  type="email"
                  value={managerEmail}
                  onChange={(e) => setManagerEmail(e.target.value)}
                  placeholder={t("manager@enseigne.com", "manager@brand.com")}
                  className="rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs sm:text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                />
                <input
                  type="text"
                  value={managerFullName}
                  onChange={(e) => setManagerFullName(e.target.value)}
                  placeholder={t("Nom complet", "Full name")}
                  className="rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs sm:text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                />
                <input
                  type="password"
                  value={managerPassword}
                  onChange={(e) => setManagerPassword(e.target.value)}
                  placeholder={t("Mot de passe (8+ car.)", "Password (8+ chars)")}
                  className="rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs sm:text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                />
              </div>
            </div>

            {/* 3. Dataset initial + Alerte e-mail + Synchro matchs */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-4 space-y-2">
                <label
                  htmlFor="plat-csv"
                  className="flex items-center gap-2 text-xs font-bold text-[#121215]"
                >
                  <Upload className="h-3.5 w-3.5 text-[#B10036]" />
                  {t(
                    "Dataset joueurs initial (.csv, optionnel)",
                    "Initial players dataset (.csv, optional)"
                  )}
                </label>
                <input
                  id="plat-csv"
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => void handleCsvChange(e)}
                  className="block w-full text-xs text-[#4B5563] file:mr-3 file:rounded-lg file:border file:border-[#D1D5DB] file:bg-white file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-[#121215]"
                />
                {csvFileName && (
                  <p className="text-[11px] font-medium text-emerald-700">
                    ✓ {csvFileName}
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-4 space-y-2">
                <label
                  htmlFor="plat-alert-email"
                  className="flex items-center gap-2 text-xs font-bold text-[#121215]"
                >
                  <Mail className="h-3.5 w-3.5 text-[#B10036]" />
                  {t(
                    "Alerte e-mail automatique (optionnel)",
                    "Automated email alert (optional)"
                  )}
                </label>
                <div className="flex gap-2">
                  <input
                    id="plat-alert-email"
                    type="email"
                    value={alertEmail}
                    onChange={(e) => setAlertEmail(e.target.value)}
                    placeholder={t("crm@enseigne.com", "crm@brand.com")}
                    className="flex-1 min-w-0 rounded-lg border border-[#D1D5DB] bg-white px-3 py-1.5 text-xs text-[#121215] focus:border-[#B10036] focus:outline-none"
                  />
                  <select
                    aria-label={t("Fréquence alerte", "Alert frequency")}
                    value={alertFrequency}
                    onChange={(e) =>
                      setAlertFrequency(
                        e.target.value as "daily" | "weekly" | "monthly"
                      )
                    }
                    className="rounded-lg border border-[#D1D5DB] bg-white px-2.5 py-1.5 text-xs font-medium text-[#121215]"
                  >
                    <option value="daily">{t("Quotidien", "Daily")}</option>
                    <option value="weekly">{t("Hebdo", "Weekly")}</option>
                    <option value="monthly">{t("Mensuel", "Monthly")}</option>
                  </select>
                </div>
              </div>
            </div>

            <label className="flex items-center gap-2.5 text-xs font-medium text-[#374151] cursor-pointer">
              <input
                type="checkbox"
                checked={syncMatches}
                onChange={(e) => setSyncMatches(e.target.checked)}
                className="h-4 w-4 rounded border-[#D1D5DB] text-[#B10036] focus:ring-[#B10036]"
              />
              <Trophy className="h-3.5 w-3.5 text-[#B10036]" />
              <span>
                {t(
                  "Synchroniser immédiatement les matchs du jour via The Odds API",
                  "Immediately sync live & upcoming sports matches via The Odds API"
                )}
              </span>
            </label>

            <div className="flex items-center justify-end">
              <button
                type="submit"
                disabled={creating}
                className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#121215] px-5 py-3 text-sm font-semibold text-white shadow-xs hover:bg-[#27272A] disabled:opacity-60 transition-colors"
              >
                {creating ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    {t("Configuration en cours...", "Provisioning...")}
                  </>
                ) : (
                  <>
                    <Sparkles className="h-4 w-4 text-[#F43F5E]" />
                    {t("Créer la plateforme", "Create platform")}
                  </>
                )}
              </button>
            </div>
          </form>

          {/* Panneau temps réel de progression */}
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
                {steps.map((st) => (
                  <li
                    key={st.id}
                    className="flex items-start gap-2.5 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-3"
                  >
                    {st.status === "running" && (
                      <Loader2 className="h-4 w-4 animate-spin text-[#B10036] shrink-0 mt-0.5" />
                    )}
                    {st.status === "done" && (
                      <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
                    )}
                    {st.status === "error" && (
                      <AlertTriangle className="h-4 w-4 text-[#B10036] shrink-0 mt-0.5" />
                    )}
                    {st.status === "pending" && (
                      <Circle className="h-4 w-4 text-[#9CA3AF] shrink-0 mt-0.5" />
                    )}
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-[#121215]">
                        {st.label}
                      </p>
                      {st.detail && (
                        <p className="text-[11px] text-[#6B7280] mt-0.5 break-words">
                          {st.detail}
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
                onClick={() => handleSwitchPlatform(createdTenant)}
                className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#95002D] transition-colors cursor-pointer"
              >
                <span>
                  {t(
                    `Ouvrir « ${createdTenant.name} »`,
                    `Open "${createdTenant.name}"`
                  )}
                </span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            )}
          </aside>
        </section>
      </div>
    </AppShell>
  );
}
