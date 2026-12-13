"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import BrandMark from "./brand-mark";
import { HELPLINE, HELPLINE_TEL } from "./helpline";

const TEXT_SIZE_KEY = "awaaz-text-size";
const textSizes = [
  { id: "small", label: "A−", scale: "90%", name: "Smaller text" },
  { id: "normal", label: "A", scale: "100%", name: "Default text size" },
  { id: "large", label: "A+", scale: "115%", name: "Larger text" },
] as const;
type TextSize = (typeof textSizes)[number]["id"];

const navItems = [
  { href: "/citizen", label: "Report a problem" },
  { href: "/", label: "Officer dashboard" },
  { href: "/callbacks", label: "Callbacks" },
  { href: "/team", label: "Team" },
];

export default function SiteHeader() {
  const pathname = usePathname();
  const [textSize, setTextSize] = useState<TextSize>("normal");

  useEffect(() => {
    const saved = window.localStorage.getItem(TEXT_SIZE_KEY);
    if (textSizes.some((size) => size.id === saved)) setTextSize(saved as TextSize);
  }, []);

  useEffect(() => {
    const scale = textSizes.find((size) => size.id === textSize)?.scale ?? "100%";
    document.documentElement.style.setProperty("--awaaz-text-scale", scale);
    window.localStorage.setItem(TEXT_SIZE_KEY, textSize);
  }, [textSize]);

  return (
    <header>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-amber-400 focus:px-4 focus:py-2 focus:font-semibold focus:text-black"
      >
        Skip to main content
      </a>
      <div className="tricolour-strip h-1.5" aria-hidden />
      <div className="bg-navy-950 text-xs text-white/85">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-1 px-4 py-1.5 sm:px-6">
          <p>
            <span lang="hi">नागरिक शिकायत सेवा</span>
            <span aria-hidden className="mx-2 text-white/40">|</span>
            Citizen Grievance Service
          </p>
          <div className="flex items-center gap-1" role="group" aria-label="Text size">
            <span className="mr-1 hidden text-white/70 sm:inline">Text size</span>
            {textSizes.map((size) => (
              <button
                key={size.id}
                type="button"
                onClick={() => setTextSize(size.id)}
                aria-pressed={textSize === size.id}
                aria-label={size.name}
                title={size.name}
                className={`min-w-7 rounded px-1.5 py-0.5 font-semibold ${textSize === size.id ? "bg-white text-navy-950" : "text-white hover:bg-white/15"}`}
              >
                {size.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <Link href="/citizen" className="flex items-center gap-3 sm:gap-4">
            <BrandMark className="h-12 w-12 shrink-0 sm:h-14 sm:w-14" />
            <span className="leading-tight">
              <span className="block text-2xl font-bold tracking-tight text-navy-900 sm:text-[1.7rem]">
                Awaaz Setu <span lang="hi" className="font-semibold text-navy-700">· आवाज़ सेतु</span>
              </span>
              <span className="block text-sm text-slate-600">Report civic problems by voice, in your own language</span>
            </span>
          </Link>
          {HELPLINE && (
            <a
              href={HELPLINE_TEL}
              className="flex items-center gap-3 rounded-lg border border-navy-100 bg-navy-50 px-4 py-2 text-navy-900 hover:border-navy-200"
            >
              <PhoneIcon />
              <span className="leading-tight">
                <span className="block text-xs font-medium uppercase tracking-wide text-slate-600">
                  Call or give a missed call
                </span>
                <span className="block text-lg font-bold">{HELPLINE}</span>
              </span>
            </a>
          )}
        </div>
      </div>

      <nav aria-label="Main" className="bg-navy-800 text-white shadow-sm">
        <ul className="mx-auto flex max-w-6xl flex-wrap px-2 sm:px-4">
          {navItems.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`block border-b-4 px-4 pb-2.5 pt-3 text-sm font-semibold ${active ? "border-saffron bg-navy-900" : "border-transparent hover:bg-navy-700"}`}
                >
                  {item.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </header>
  );
}

function PhoneIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-6 w-6 text-navy-700" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path strokeLinecap="round" strokeLinejoin="round" d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2" />
    </svg>
  );
}
