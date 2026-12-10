import Link from "next/link";
import BrandMark from "./brand-mark";

const languages = [
  { lang: "hi", label: "हिन्दी" },
  { lang: "en", label: "English" },
  { lang: "te", label: "తెలుగు" },
  { lang: "ta", label: "தமிழ்" },
  { lang: "bn", label: "বাংলা" },
  { lang: "mr", label: "मराठी" },
  { lang: "kn", label: "ಕನ್ನಡ" },
  { lang: "ml", label: "മലയാളം" },
];

export default function SiteFooter() {
  return (
    <footer className="mt-16 bg-navy-950 text-sm text-white/80">
      <div className="mx-auto grid max-w-6xl gap-8 px-4 py-10 sm:px-6 md:grid-cols-3">
        <div>
          <div className="mb-3 flex items-center gap-3">
            <BrandMark className="h-10 w-10" />
            <p className="text-base font-semibold text-white">Awaaz Setu</p>
          </div>
          <p className="leading-relaxed">
            A voice-first grievance service. Citizens report civic problems by speaking, and every
            complaint is filed with a ticket number for follow-up.
          </p>
        </div>
        <div>
          <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-white">Services</h2>
          <ul className="space-y-2">
            <li><Link href="/citizen" className="underline-offset-4 hover:text-white hover:underline">Report a civic problem</Link></li>
            <li><Link href="/" className="underline-offset-4 hover:text-white hover:underline">Officer dashboard</Link></li>
          </ul>
        </div>
        <div>
          <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-white">Languages supported</h2>
          <ul className="flex flex-wrap gap-2">
            {languages.map((item) => (
              <li key={item.lang} lang={item.lang} className="rounded border border-white/20 px-2 py-0.5">
                {item.label}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="border-t border-white/10">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-4 text-xs text-white/65 sm:px-6">
          <p>
            In an emergency, or if someone is badly hurt, call <strong className="text-white">112</strong> first.
          </p>
          <p>© {new Date().getFullYear()} Awaaz Setu</p>
        </div>
      </div>
      <div className="tricolour-strip h-1" aria-hidden />
    </footer>
  );
}
