import Link from "next/link";
import type { Officer } from "./officer-sign-in";
import { roleLabels } from "./officer";

/** Shown on a page the signed-in officer's role does not use, with where to go instead. */
export default function RoleNotice({
  officer,
  what,
  href,
  linkText,
  onSignOut,
}: {
  officer: Officer;
  what: string;
  href: string;
  linkText: string;
  onSignOut: () => void;
}) {
  return (
    <main className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
      <div className="mx-auto max-w-lg rounded-md border border-slate-200 border-t-4 border-t-navy-800 bg-white p-6 shadow-sm">
        <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">{roleLabels[officer.role]}</p>
        <h1 className="mt-1 text-2xl font-bold text-navy-950">{what}</h1>
        <p className="mt-2 text-slate-700">Signed in as {officer.name}. Your role does not use this page.</p>
        <div className="mt-5 flex flex-wrap items-center gap-4">
          <Link href={href} className="rounded-md bg-navy-800 px-4 py-2 font-semibold text-white hover:bg-navy-900">{linkText}</Link>
          <button type="button" onClick={onSignOut} className="font-semibold text-navy-700 underline underline-offset-4">Sign out</button>
        </div>
      </div>
    </main>
  );
}
