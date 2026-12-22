"use client";

/**
 * CONTEXTE DE LA PAGE `/login` (Écran de connexion) :
 * - Ce que fait l'utilisateur : choisit sa plateforme, saisit e-mail + mot de passe
 *   (avec option « Se souvenir de moi ») et entre dans son espace dédié.
 * - Routes backend appelées :
 *   - `GET /api/v1/tenants` (remplit la liste déroulante des plateformes).
 *   - `POST /api/v1/auth/login` (vérifie les identifiants et renvoie le jeton JWT).
 * - En cas d'erreur de chargement de la liste, vérifier que FastAPI tourne sur le port 8000.
 */

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  ChevronDown,
  Eye,
  EyeOff,
  HelpCircle,
  Loader2,
  RefreshCw,
} from "lucide-react";

import { LoginArtworkPanel } from "@/components/auth/LoginArtworkPanel";
import { LanguageSwitcher } from "@/components/i18n/LanguageSwitcher";
import { ApiError, fetchTenants, loginWithBrand } from "@/lib/api";
import { useLanguage } from "@/lib/i18n";
import { readSession, saveSession } from "@/lib/session";
import type { Tenant } from "@/lib/types";

export default function LoginPage() {
  const router = useRouter();
  const { t } = useLanguage();

  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantsLoading, setTenantsLoading] = useState(true);
  const [tenantsError, setTenantsError] = useState<string | null>(null);

  const [selectedSlug, setSelectedSlug] = useState<string>("");
  const [platformOpen, setPlatformOpen] = useState<boolean>(false);
  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [rememberMe, setRememberMe] = useState<boolean>(false);
  const [showPassword, setShowPassword] = useState<boolean>(false);
  const [showForgotHelp, setShowForgotHelp] = useState<boolean>(false);

  const [submitting, setSubmitting] = useState<boolean>(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const dropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleOutside(event: MouseEvent) {
      if (
        dropdownRef.current &&
        !dropdownRef.current.contains(event.target as Node)
      ) {
        setPlatformOpen(false);
      }
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setPlatformOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  const applyLoadedTenants = useCallback((list: Tenant[]) => {
    setTenants(list);
    setSelectedSlug((prev) =>
      prev && list.some((item) => item.slug === prev) ? prev : ""
    );
  }, []);

  const retryLoadTenants = useCallback(async () => {
    setTenantsLoading(true);
    setTenantsError(null);
    try {
      const list = await fetchTenants();
      applyLoadedTenants(list);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : t(
              "Impossible de charger les plateformes disponibles.",
              "Unable to load available platforms."
            );
      setTenantsError(msg);
    } finally {
      setTenantsLoading(false);
    }
  }, [applyLoadedTenants, t]);

  useEffect(() => {
    const existing = readSession();
    if (existing) {
      router.replace("/dashboard");
      return;
    }

    let cancelled = false;
    async function init() {
      try {
        const list = await fetchTenants();
        if (!cancelled) {
          applyLoadedTenants(list);
          setTenantsError(null);
        }
      } catch (err) {
        if (!cancelled) {
          const msg =
            err instanceof ApiError
              ? err.message
              : "Impossible de charger les plateformes disponibles.";
          setTenantsError(msg);
        }
      } finally {
        if (!cancelled) {
          setTenantsLoading(false);
        }
      }
    }

    void init();
    return () => {
      cancelled = true;
    };
  }, [applyLoadedTenants, router]);

  const selectedTenant = useMemo(
    () => tenants.find((item) => item.slug === selectedSlug) ?? null,
    [tenants, selectedSlug]
  );

  function handleComboboxKeyDown(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!platformOpen) {
        setPlatformOpen(true);
        if (tenants.length === 0 && !tenantsLoading) {
          void retryLoadTenants();
        }
        return;
      }
      if (tenants.length === 0) return;
      const currentIdx = tenants.findIndex((item) => item.slug === selectedSlug);
      const step = event.key === "ArrowDown" ? 1 : -1;
      const nextIdx =
        currentIdx === -1
          ? 0
          : (currentIdx + step + tenants.length) % tenants.length;
      setSelectedSlug(tenants[nextIdx].slug);
      setSubmitError(null);
    } else if (event.key === "Enter" || event.key === " ") {
      if (platformOpen && selectedSlug) {
        event.preventDefault();
        setPlatformOpen(false);
      }
    }
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitError(null);

    if (tenantsLoading) {
      setSubmitError(
        t(
          "Chargement des plateformes en cours, veuillez patienter.",
          "Loading platforms, please wait."
        )
      );
      return;
    }
    if (tenants.length === 0) {
      setSubmitError(
        t(
          "Aucune plateforme chargée. Vérifiez que le serveur API est démarré puis cliquez sur Réessayer.",
          "No platforms loaded. Verify that the API server is running and click Retry."
        )
      );
      return;
    }
    if (!selectedSlug) {
      setSubmitError(
        t(
          "Veuillez d'abord choisir votre plateforme dans la liste.",
          "Please select your platform from the list first."
        )
      );
      return;
    }
    if (!email.trim() || !password) {
      setSubmitError(
        t(
          "Veuillez saisir votre e-mail et votre mot de passe.",
          "Please enter your email and password."
        )
      );
      return;
    }

    setSubmitting(true);
    try {
      const auth = await loginWithBrand({
        tenant_slug: selectedSlug,
        email: email.trim(),
        password,
        remember_me: rememberMe,
      });

      const fallbackTenant: Tenant = selectedTenant ?? {
        id: `ten_${auth.user.tenant_slug}`,
        slug: auth.user.tenant_slug,
        name: auth.user.tenant_slug,
        domain: "",
        country_code: "CI",
        currency: "USD",
        primary_color: "#B10036",
        secondary_color: "#18181B",
        payment_methods: [],
        scraper_adapter: "legal_odds_api",
        is_active: true,
      };

      saveSession(
        {
          token: auth.access_token,
          user: auth.user,
          tenant: fallbackTenant,
          rememberMe,
        },
        rememberMe
      );
      router.push("/dashboard");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : t(
              "Échec de connexion. Vérifiez vos identifiants.",
              "Sign-in failed. Please check your credentials."
            );
      setSubmitError(msg);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="min-h-screen bg-[#FCFBFA] p-3 sm:p-5 lg:p-6">
      <div className="mx-auto grid min-h-[calc(100vh-1.5rem)] sm:min-h-[calc(100vh-2.5rem)] lg:min-h-[calc(100vh-3rem)] max-w-[1440px] grid-cols-1 gap-4 lg:grid-cols-2 lg:gap-6">
        {/* Moitié gauche : Panneau visuel éditorial Kora (masqué sur mobile) */}
        <LoginArtworkPanel />

        {/* Moitié droite : Sélecteur Langue + Formulaire centré verticalement */}
        <section
          aria-label={t("Connexion à l'espace marque", "Sign in to brand workspace")}
          className="flex flex-col items-center justify-between px-4 py-6 sm:px-10 sm:py-8"
        >
          <div className="flex w-full justify-end">
            <LanguageSwitcher compact />
          </div>

          <div className="flex flex-1 w-full max-w-[400px] flex-col items-center justify-center py-4">
            {/* Logo Kora */}
            <div className="mb-20 flex items-center justify-center">
              <Image
                src="/brands/kora.png?v=2"
                alt="Kora"
                width={440}
                height={110}
                priority
                unoptimized
                className="h-16 sm:h-20 lg:h-24 w-auto max-w-[340px] object-contain"
              />
            </div>

            {/* Titre et sous-titre */}
            <div className="mb-16 w-full text-center">
              <h1 className="font-serif text-[2.2rem] sm:text-[2.45rem] font-semibold leading-tight tracking-[-0.02em] text-[#121215]">
                {t("Connexion", "Sign in")}
              </h1>
              <p className="mt-1 text-xs sm:text-[13px] text-[#6B7280]">
                {t(
                  "Choisissez votre plateforme puis entrez vos identifiants.",
                  "Select your platform then enter your credentials."
                )}
              </p>
            </div>

            {tenantsError && (
              <div
                role="alert"
                className="mb-4 flex w-full items-start justify-between gap-3 rounded-xl border border-[#B10036]/25 bg-[#B10036]/5 p-3.5 text-xs text-[#881337]"
              >
                <div className="flex items-start gap-2.5">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#B10036]" />
                  <span>{tenantsError}</span>
                </div>
                <button
                  type="button"
                  onClick={() => void retryLoadTenants()}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#D1D5DB] bg-white px-2.5 py-1 font-medium text-[#121215] hover:bg-[#F9FAFB]"
                >
                  <RefreshCw className="h-3 w-3" />
                  {t("Réessayer", "Retry")}
                </button>
              </div>
            )}

            <form onSubmit={handleSubmit} className="w-full space-y-4" noValidate>
              {/* 1. Sélecteur de Plateforme custom EN PREMIER */}
              <div ref={dropdownRef} className="relative">
                <label
                  htmlFor="platform-select"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  {t("Plateforme", "Platform")}
                </label>

                <input type="hidden" name="tenant_slug" value={selectedSlug} />
                <button
                  type="button"
                  id="platform-select"
                  role="combobox"
                  aria-expanded={platformOpen}
                  aria-haspopup="listbox"
                  aria-controls="platform-listbox"
                  disabled={submitting}
                  onKeyDown={handleComboboxKeyDown}
                  onClick={() => {
                    const nextOpen = !platformOpen;
                    setPlatformOpen(nextOpen);
                    if (nextOpen && tenants.length === 0 && !tenantsLoading) {
                      void retryLoadTenants();
                    }
                  }}
                  className={`flex w-full cursor-pointer items-center justify-between gap-3 rounded-xl border bg-white px-4 py-3 text-left text-sm shadow-[0_1px_2px_rgba(18,18,21,0.04)] transition-colors focus:outline-none focus:ring-3 focus:ring-[#B10036]/12 disabled:cursor-not-allowed disabled:opacity-60 ${
                    platformOpen
                      ? "border-[#B10036]"
                      : "border-[#D1D5DB] hover:border-[#9CA3AF]"
                  }`}
                >
                  {selectedTenant ? (
                    <span className="flex items-center gap-2.5 truncate font-medium text-[#121215]">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ backgroundColor: selectedTenant.primary_color }}
                      />
                      <span className="truncate">
                        {selectedTenant.name} ({selectedTenant.currency} ·{" "}
                        {selectedTenant.country_code})
                      </span>
                    </span>
                  ) : (
                    <span className="truncate font-normal text-[#6B7280]">
                      {tenantsLoading
                        ? t("Chargement des plateformes...", "Loading platforms...")
                        : tenants.length === 0
                          ? t("Aucune plateforme chargée...", "No platform loaded...")
                          : t("Choisissez votre plateforme...", "Select your platform...")}
                    </span>
                  )}

                  <ChevronDown
                    aria-hidden="true"
                    className={`h-4 w-4 shrink-0 text-[#121215] transition-transform duration-150 ${
                      platformOpen ? "rotate-180" : ""
                    }`}
                  />
                </button>

                {platformOpen && (
                  <ul
                    id="platform-listbox"
                    role="listbox"
                    aria-label={t("Liste des plateformes", "Platforms list")}
                    className="absolute left-0 right-0 z-30 mt-1.5 max-h-60 overflow-auto rounded-xl border border-[#E5E7EB] bg-white py-1.5 shadow-[0_14px_34px_-12px_rgba(18,18,21,0.22)]"
                  >
                    {tenants.length === 0 ? (
                      <li
                        role="presentation"
                        className="flex items-center justify-between gap-2 px-4 py-2.5 text-xs text-[#6B7280]"
                      >
                        <span>
                          {tenantsLoading
                            ? t("Chargement des plateformes...", "Loading platforms...")
                            : t("Aucune plateforme disponible", "No platforms available")}
                        </span>
                        {!tenantsLoading && (
                          <button
                            type="button"
                            onClick={() => void retryLoadTenants()}
                            className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-[#D1D5DB] bg-white px-2 py-1 text-[11px] font-medium text-[#121215] hover:bg-[#F9FAFB]"
                          >
                            <RefreshCw className="h-3 w-3" />
                            {t("Recharger la liste", "Reload list")}
                          </button>
                        )}
                      </li>
                    ) : (
                      tenants.map((tenant) => {
                        const isSelected = tenant.slug === selectedSlug;
                        return (
                          <li key={tenant.id} role="presentation">
                            <button
                              type="button"
                              role="option"
                              aria-selected={isSelected}
                              onClick={() => {
                                setSelectedSlug(tenant.slug);
                                setPlatformOpen(false);
                                setSubmitError(null);
                              }}
                              className={`flex w-full cursor-pointer items-center justify-between gap-3 px-4 py-2.5 text-left text-sm transition-colors ${
                                isSelected
                                  ? "bg-[#B10036]/8 font-semibold text-[#121215]"
                                  : "text-[#1F2937] hover:bg-[#F9FAFB]"
                              }`}
                            >
                              <span className="flex items-center gap-2.5 truncate">
                                <span
                                  className="h-2.5 w-2.5 shrink-0 rounded-full"
                                  style={{ backgroundColor: tenant.primary_color }}
                                />
                                <span className="truncate">
                                  {tenant.name} ({tenant.currency} ·{" "}
                                  {tenant.country_code})
                                </span>
                              </span>
                              {isSelected && (
                                <Check className="h-4 w-4 shrink-0 text-[#B10036]" />
                              )}
                            </button>
                          </li>
                        );
                      })
                    )}
                  </ul>
                )}
              </div>

              {/* 2. Email */}
              <div>
                <label
                  htmlFor="login-email"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  {t("Adresse e-mail", "Email address")}
                </label>
                <input
                  id="login-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder={t("prenom.nom@kora.ai", "firstname.lastname@kora.ai")}
                  disabled={submitting}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-4 py-3 text-sm text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] placeholder:text-[#9CA3AF] transition-colors hover:border-[#9CA3AF] focus:border-[#B10036] focus:outline-none focus:ring-3 focus:ring-[#B10036]/12 disabled:opacity-60"
                />
              </div>

              {/* 3. Mot de passe avec bascule visibilité + Se souvenir de moi / Mot de passe oublié en dessous */}
              <div>
                <label
                  htmlFor="login-password"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  {t("Mot de passe", "Password")}
                </label>

                <div className="relative">
                  <input
                    id="login-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder={t("Entrez votre mot de passe", "Enter your password")}
                    disabled={submitting}
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white py-3 pl-4 pr-11 text-sm text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] placeholder:text-[#9CA3AF] transition-colors hover:border-[#9CA3AF] focus:border-[#B10036] focus:outline-none focus:ring-3 focus:ring-[#B10036]/12 disabled:opacity-60"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={
                      showPassword
                        ? t("Masquer le mot de passe", "Hide password")
                        : t("Afficher le mot de passe", "Show password")
                    }
                    className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-[#4B5563] hover:bg-[#F3F4F6] hover:text-[#121215]"
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" />
                    ) : (
                      <Eye className="h-4 w-4" />
                    )}
                  </button>
                </div>

                <div className="mt-2.5 flex items-center justify-between gap-2">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[#374151] select-none">
                    <input
                      type="checkbox"
                      checked={rememberMe}
                      onChange={(e) => setRememberMe(e.target.checked)}
                      disabled={submitting}
                      className="h-4 w-4 cursor-pointer rounded border-[#D1D5DB] accent-[#B10036]"
                    />
                    <span>{t("Se souvenir de moi", "Remember me")}</span>
                  </label>

                  <button
                    type="button"
                    onClick={() => setShowForgotHelp((prev) => !prev)}
                    className="cursor-pointer text-xs font-medium text-[#B10036] hover:underline focus:outline-none"
                  >
                    {t("Mot de passe oublié ?", "Forgot password?")}
                  </button>
                </div>

                {showForgotHelp && (
                  <div
                    role="note"
                    className="mt-2.5 flex items-start justify-between gap-2.5 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-3 text-xs text-[#374151]"
                  >
                    <div className="flex items-start gap-2">
                      <HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#B10036]" />
                      <span>
                        {t(
                          "Pour réinitialiser votre accès, contactez votre administrateur Kora ou écrivez à support@kora.ai en précisant votre plateforme.",
                          "To reset your access, contact your Kora administrator or email support@kora.ai with your platform name."
                        )}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowForgotHelp(false)}
                      className="shrink-0 text-[11px] font-medium text-[#6B7280] hover:text-[#121215]"
                    >
                      {t("Fermer", "Close")}
                    </button>
                  </div>
                )}
              </div>

              {/* Erreur API / validation */}
              {submitError && (
                <div
                  role="alert"
                  className="flex items-start gap-2.5 rounded-xl border border-[#B10036]/25 bg-[#B10036]/5 px-3.5 py-3 text-xs text-[#881337]"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#B10036]" />
                  <span>{submitError}</span>
                </div>
              )}

              {/* Bouton principal cramoisi */}
              <div className="pt-12">
                <button
                  type="submit"
                  disabled={submitting}
                  className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-3.5 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors duration-200 hover:bg-[#8E002B] focus:outline-none focus:ring-3 focus:ring-[#B10036]/30 disabled:cursor-not-allowed disabled:opacity-65"
                >
                  {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                  <span>
                    {submitting
                      ? t("Connexion en cours...", "Signing in...")
                      : t("Se connecter", "Sign in")}
                  </span>
                </button>
              </div>
            </form>
          </div>

          {/* Pied de page sans orphelin sur desktop ni mobile */}
          <p className="mt-6 text-center text-[10px] sm:text-[11px] text-[#6B7280] whitespace-nowrap">
            {t(
              "Accès réservé Marketing & Direction · Isolation multi-marques active",
              "Marketing & Leadership access only · Multi-brand isolation active"
            )}
          </p>
        </section>
      </div>
    </main>
  );
}
