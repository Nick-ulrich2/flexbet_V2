"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

export type Language = "fr" | "en";

const LANG_STORAGE_KEY = "flexbet_v2_lang";

interface LanguageContextValue {
  lang: Language;
  isEn: boolean;
  locale: string;
  setLang: (next: Language) => void;
  t: (fr: string, en: string) => string;
}

const LanguageContext = createContext<LanguageContextValue>({
  lang: "fr",
  isEn: false,
  locale: "fr-FR",
  setLang: () => undefined,
  t: (fr: string) => fr,
});

export function LanguageProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Language>("fr");

  useEffect(() => {
    const timer = window.setTimeout(() => {
      try {
        const saved = window.localStorage.getItem(LANG_STORAGE_KEY);
        if (saved === "en" || saved === "fr") {
          setLangState(saved);
          document.documentElement.lang = saved;
        }
      } catch {
        // Ignore storage errors cleanly
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  const setLang = useCallback((next: Language) => {
    setLangState(next);
    if (typeof window !== "undefined") {
      document.documentElement.lang = next;
      try {
        window.localStorage.setItem(LANG_STORAGE_KEY, next);
      } catch {
        // Ignore storage quota errors
      }
    }
  }, []);

  const value = useMemo<LanguageContextValue>(
    () => ({
      lang,
      isEn: lang === "en",
      locale: lang === "en" ? "en-US" : "fr-FR",
      setLang,
      t: (fr: string, en: string) => (lang === "en" ? en : fr),
    }),
    [lang, setLang]
  );

  return (
    <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>
  );
}

export function useLanguage(): LanguageContextValue {
  return useContext(LanguageContext);
}

const PERSONA_EN_MAP: Record<string, string> = {
  "VIP / High-Rollers à Sécuriser": "VIP / High-Rollers to Retain",
  "Parieurs Sportifs Fidèles": "Loyal Sports Bettors",
  "Passionnés Casino & Crash Games": "Casino & Crash Games Players",
  "Parieurs Sportifs Volatils (À Fidéliser)": "Volatile Sports Bettors",
};

export function translatePersona(persona: string, lang: Language): string {
  if (lang === "fr") return persona;
  return PERSONA_EN_MAP[persona] ?? persona;
}

export function translateRiskLevel(risk: string, lang: Language): string {
  if (lang === "fr") return risk;
  const low = risk.trim().toLowerCase();
  if (low === "critique") return "Urgent";
  if (low === "modéré" || low === "modere") return "To monitor";
  if (low === "faible") return "Low";
  return risk;
}

const SPORT_GROUP_EN_MAP: Record<string, string> = {
  Tous: "All sports",
  Football: "Soccer",
  Basketball: "Basketball",
  "Football américain": "American Football",
  "Hockey sur glace": "Ice Hockey",
  MMA: "MMA",
  Boxe: "Boxing",
  Rugby: "Rugby",
  Cricket: "Cricket",
  Handball: "Handball",
  "Football australien": "Aussie Rules",
  Tennis: "Tennis",
  "Autres sports": "Other sports",
};

export function translateSportGroup(group: string, lang: Language): string {
  if (lang === "fr") return group;
  return SPORT_GROUP_EN_MAP[group] ?? group;
}

export function translateReason(reason: string, lang: Language): string {
  if (lang === "fr") return reason;
  const text = reason.trim();
  return text
    .replace(/Inactivité prolongée/gi, "Extended inactivity")
    .replace(/Inactivité récente/gi, "Recent inactivity")
    .replace(/Inactivité/gi, "Inactivity")
    .replace(/Échecs de paiement/gi, "Payment failures")
    .replace(/Échec de paiement/gi, "Payment failure")
    .replace(/Échecs paiement/gi, "Payment failures")
    .replace(/Baisse d'activité/gi, "Drop in activity")
    .replace(/Baisse de mises/gi, "Lower stakes")
    .replace(/Satisfaction en baisse/gi, "Declining satisfaction")
    .replace(/Score de satisfaction faible/gi, "Low satisfaction score")
    .replace(/Risque de décrochage/gi, "Churn risk")
    .replace(/jours?/gi, "days")
    .replace(/paiements?/gi, "payments");
}
