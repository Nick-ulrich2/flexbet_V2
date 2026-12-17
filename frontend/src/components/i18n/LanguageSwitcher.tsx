"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Check, ChevronDown, Globe } from "lucide-react";

import { useLanguage, type Language } from "@/lib/i18n";

const LANGUAGE_OPTIONS: Array<{
  code: Language;
  label: string;
  flag: string;
}> = [
  { code: "fr", label: "Français", flag: "🇫🇷" },
  { code: "en", label: "English", flag: "🇬🇧" },
];

interface LanguageSwitcherProps {
  compact?: boolean;
  dropUp?: boolean;
}

/**
 * Sélecteur bilingue FR / EN accessible partout avec icône globe et drapeaux.
 */
export function LanguageSwitcher({
  compact = false,
  dropUp = false,
}: LanguageSwitcherProps) {
  const { lang, setLang, t } = useLanguage();
  const [open, setOpen] = useState(false);
  const listboxId = useId();
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleOutside(event: MouseEvent) {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  const currentOption =
    LANGUAGE_OPTIONS.find((opt) => opt.code === lang) ?? LANGUAGE_OPTIONS[0];

  return (
    <div
      ref={containerRef}
      className={`relative ${compact ? "inline-block" : "w-full"}`}
    >
      <button
        type="button"
        role="combobox"
        aria-expanded={open}
        aria-controls={listboxId}
        aria-haspopup="listbox"
        aria-label={t("Choisir la langue", "Select language")}
        onClick={() => setOpen((prev) => !prev)}
        className={`flex cursor-pointer items-center justify-between gap-2 rounded-xl border border-[#E5E7EB] bg-white text-xs font-medium text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] transition-colors hover:border-[#D1D5DB] hover:bg-[#F9FAFB] focus:border-[#B10036] focus:outline-none ${
          compact ? "px-3 py-1.5" : "w-full px-3.5 py-2.5"
        }`}
      >
        <span className="flex items-center gap-2 truncate">
          <Globe className="h-3.5 w-3.5 shrink-0 text-[#B10036]" />
          <span>{t("Langue", "Language")}</span>
          <span className="text-[#9CA3AF]">·</span>
          <span className="inline-flex items-center gap-1 font-semibold text-[#121215]">
            <span aria-hidden="true">{currentOption.flag}</span>
            <span>{compact ? currentOption.code.toUpperCase() : currentOption.label}</span>
          </span>
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-[#6B7280] transition-transform duration-150 ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      {open && (
        <ul
          id={listboxId}
          role="listbox"
          aria-label={t("Langues disponibles", "Available languages")}
          className={`absolute z-40 min-w-[170px] rounded-xl border border-[#E5E7EB] bg-white py-1 shadow-[0_12px_28px_-10px_rgba(18,18,21,0.18)] ${
            dropUp ? "bottom-full mb-1.5 left-0 right-0" : "top-full mt-1.5 right-0"
          } ${compact ? "w-44" : "left-0 right-0"}`}
        >
          {LANGUAGE_OPTIONS.map((opt) => {
            const active = opt.code === lang;
            return (
              <li key={opt.code} role="presentation">
                <button
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => {
                    setLang(opt.code);
                    setOpen(false);
                  }}
                  className={`flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-2 text-left text-xs transition-colors ${
                    active
                      ? "bg-[#B10036]/[0.07] font-semibold text-[#B10036]"
                      : "text-[#374151] hover:bg-[#F9FAFB] hover:text-[#121215]"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <span aria-hidden="true" className="text-sm leading-none">
                      {opt.flag}
                    </span>
                    <span>{opt.label}</span>
                  </span>
                  {active && <Check className="h-3.5 w-3.5 text-[#B10036]" />}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
