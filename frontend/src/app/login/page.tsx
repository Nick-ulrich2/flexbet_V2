"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, ChevronDown, Eye, EyeOff, Loader2, RefreshCw } from "lucide-react";

import { LoginArtworkPanel } from "@/components/auth/LoginArtworkPanel";
import { ApiError, fetchTenants, loginWithBrand } from "@/lib/api";
import { getBrandLogoPath, readSession, saveSession } from "@/lib/session";
import type { Tenant } from "@/lib/types";

export default function LoginPage() {
  const router = useRouter();

  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantsLoading, setTenantsLoading] = useState(true);
  const [tenantsError, setTenantsError] = useState<string | null>(null);

  const [selectedSlug, setSelectedSlug] = useState<string>("");
  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [showPassword, setShowPassword] = useState<boolean>(false);

  const [submitting, setSubmitting] = useState<boolean>(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const applyLoadedTenants = useCallback((list: Tenant[]) => {
    setTenants(list);
    if (list.length > 0) {
      setSelectedSlug((prev) =>
        prev && list.some((t) => t.slug === prev) ? prev : list[0].slug
      );
    }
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
          : "Impossible de charger les plateformes disponibles.";
      setTenantsError(msg);
    } finally {
      setTenantsLoading(false);
    }
  }, [applyLoadedTenants]);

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

  const brandLogo = getBrandLogoPath(selectedTenant?.slug);
  const emailPlaceholder = selectedTenant?.domain
    ? `manager@${selectedTenant.domain}`
    : "manager@bet-platform-1.local";

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitError(null);

    if (!selectedSlug) {
      setSubmitError("Veuillez d'abord sélectionner votre plateforme.");
      return;
    }
    if (!email.trim() || !password) {
      setSubmitError("Veuillez saisir votre e-mail et votre mot de passe.");
      return;
    }

    setSubmitting(true);
    try {
      const auth = await loginWithBrand({
        tenant_slug: selectedSlug,
        email: email.trim(),
        password,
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

      saveSession({
        token: auth.access_token,
        user: auth.user,
        tenant: fallbackTenant,
      });
      router.push("/dashboard");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : "Échec de connexion. Vérifiez vos identifiants.";
      setSubmitError(msg);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="min-h-screen bg-[#FCFBFA] p-3 sm:p-5 lg:p-6">
      <div className="mx-auto grid min-h-[calc(100vh-1.5rem)] sm:min-h-[calc(100vh-2.5rem)] lg:min-h-[calc(100vh-3rem)] max-w-[1440px] grid-cols-1 gap-4 lg:grid-cols-2 lg:gap-6">
        {/* Moitié gauche : Panneau visuel éditorial */}
        <LoginArtworkPanel selectedTenant={selectedTenant} />

        {/* Moitié droite : Formulaire minimaliste centré */}
        <section
          aria-label="Connexion à l'espace marque"
          className="flex flex-col items-center justify-between px-4 py-6 sm:px-10 sm:py-10"
        >
          {/* Logo marque en haut */}
          <div className="flex flex-col items-center gap-2.5">
            <div className="relative h-9 w-44 flex items-center justify-center">
              <Image
                src={brandLogo}
                alt={selectedTenant?.name || "FlexBet Retention AI"}
                width={176}
                height={36}
                priority
                className="h-9 w-auto object-contain"
              />
            </div>
            {selectedTenant && (
              <div className="inline-flex items-center gap-2 rounded-full border border-[#E5E7EB] bg-white px-3 py-1 text-[11px] font-medium text-[#4B5563] shadow-2xs">
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: selectedTenant.primary_color }}
                />
                <span>
                  {selectedTenant.name} · {selectedTenant.currency}
                </span>
              </div>
            )}
          </div>

          {/* Formulaire principal */}
          <div className="my-8 w-full max-w-[390px]">
            <div className="mb-8 text-center">
              <h1 className="font-serif text-[2.15rem] sm:text-[2.5rem] font-semibold tracking-[-0.02em] text-[#121215]">
                Connexion
              </h1>
              <p className="mt-2 text-xs sm:text-[13px] text-[#6B7280]">
                Choisissez votre plateforme puis entrez vos identifiants.
              </p>
            </div>

            {tenantsError && (
              <div
                role="alert"
                className="mb-5 flex items-start justify-between gap-3 rounded-xl border border-[#B10036]/25 bg-[#B10036]/5 p-3.5 text-xs text-[#881337]"
              >
                <div className="flex items-start gap-2.5">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#B10036]" />
                  <span>{tenantsError}</span>
                </div>
                <button
                  type="button"
                  onClick={() => void retryLoadTenants()}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-white px-2.5 py-1 font-medium text-[#121215] border border-[#E5E7EB] hover:bg-[#F9FAFB]"
                >
                  <RefreshCw className="h-3 w-3" />
                  Réessayer
                </button>
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              {/* 1. Sélecteur de Plateforme EN PREMIER */}
              <div>
                <label
                  htmlFor="platform-select"
                  className="mb-1.5 block text-xs font-medium text-[#1F2937]"
                >
                  Plateforme
                </label>

                {tenantsLoading ? (
                  <div className="h-[46px] w-full animate-pulse rounded-xl bg-[#F3F4F6]" />
                ) : (
                  <div className="relative">
                    <select
                      id="platform-select"
                      name="tenant_slug"
                      value={selectedSlug}
                      onChange={(e) => {
                        setSelectedSlug(e.target.value);
                        setSubmitError(null);
                      }}
                      disabled={tenants.length === 0 || submitting}
                      className="clean-select w-full rounded-xl border border-[#E5E7EB] bg-[#F3F4F6] py-3 pl-4 pr-10 text-sm font-medium text-[#121215] transition-colors focus:border-[#B10036] focus:bg-white focus:outline-none focus:ring-3 focus:ring-[#B10036]/10 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {tenants.length === 0 ? (
                        <option value="">Aucune plateforme disponible</option>
                      ) : (
                        tenants.map((tenant) => (
                          <option key={tenant.id} value={tenant.slug}>
                            {tenant.name} ({tenant.currency} · {tenant.country_code})
                          </option>
                        ))
                      )}
                    </select>
                    <ChevronDown
                      aria-hidden="true"
                      className="pointer-events-none absolute right-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6B7280]"
                    />
                  </div>
                )}
              </div>

              {/* 2. Email */}
              <div>
                <label
                  htmlFor="login-email"
                  className="mb-1.5 block text-xs font-medium text-[#1F2937]"
                >
                  Adresse e-mail
                </label>
                <input
                  id="login-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder={emailPlaceholder}
                  disabled={submitting}
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F3F4F6] px-4 py-3 text-sm text-[#121215] placeholder:text-[#9CA3AF] transition-colors focus:border-[#B10036] focus:bg-white focus:outline-none focus:ring-3 focus:ring-[#B10036]/10 disabled:opacity-60"
                />
              </div>

              {/* 3. Mot de passe avec bascule visibilité */}
              <div>
                <label
                  htmlFor="login-password"
                  className="mb-1.5 block text-xs font-medium text-[#1F2937]"
                >
                  Mot de passe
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
                    placeholder="Entrez votre mot de passe"
                    disabled={submitting}
                    className="w-full rounded-xl border border-[#E5E7EB] bg-[#F3F4F6] py-3 pl-4 pr-11 text-sm text-[#121215] placeholder:text-[#9CA3AF] transition-colors focus:border-[#B10036] focus:bg-white focus:outline-none focus:ring-3 focus:ring-[#B10036]/10 disabled:opacity-60"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={
                      showPassword
                        ? "Masquer le mot de passe"
                        : "Afficher le mot de passe"
                    }
                    className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-[#6B7280] hover:bg-black/5 hover:text-[#121215]"
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" />
                    ) : (
                      <Eye className="h-4 w-4" />
                    )}
                  </button>
                </div>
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

              {/* Bouton principal */}
              <div className="pt-2">
                <button
                  type="submit"
                  disabled={submitting || tenantsLoading || tenants.length === 0}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#121215] px-4 py-3.5 text-sm font-medium text-[#FCFBFA] shadow-sm transition-colors duration-200 hover:bg-[#B10036] focus:outline-none focus:ring-3 focus:ring-[#B10036]/25 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                  <span>{submitting ? "Connexion en cours..." : "Se connecter"}</span>
                </button>
              </div>
            </form>
          </div>

          {/* Pied de page sobre */}
          <p className="text-center text-[11px] text-[#9CA3AF]">
            Accès réservé aux équipes Marketing &amp; Direction · Isolation multi-marques active
          </p>
        </section>
      </div>
    </main>
  );
}
