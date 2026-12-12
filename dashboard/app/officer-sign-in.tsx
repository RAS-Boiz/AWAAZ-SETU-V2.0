"use client";

import Link from "next/link";
import { useState } from "react";

import type { WardIdentity } from "./ward-label";

export type Role = "admin" | "supervisor" | "ward_officer" | "callback_agent";
export type Officer = { id: string; email: string; name: string; role: Role; is_active: boolean; wards: WardIdentity[] };

export default function OfficerSignIn({
  apiUrl,
  onSignedIn,
  notice,
}: {
  apiUrl: string;
  onSignedIn: (officer: Officer) => void;
  notice?: string;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`${apiUrl}/auth/officer/login`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!response.ok) {
        const body = (await response.json().catch(() => ({}))) as { detail?: unknown };
        setError(typeof body.detail === "string" ? `${body.detail}.` : `Sign-in failed (error ${response.status}).`);
        return;
      }
      setPassword("");
      onSignedIn((await response.json()) as Officer);
    } catch {
      setError("The sign-in service cannot be reached. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
      <div className="mx-auto max-w-md">
        <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">Officer workspace</p>
        <h1 className="mt-1 text-3xl font-bold tracking-tight text-navy-950">Sign in</h1>
        <p className="mt-2 text-slate-700">
          For department officers who handle grievance tickets. Citizens do not need an account:{" "}
          <Link href="/citizen" className="font-semibold text-navy-700 underline underline-offset-4">report a problem here</Link>.
        </p>

        <form onSubmit={submit} className="mt-6 rounded-md border border-slate-200 border-t-4 border-t-navy-800 bg-white p-6 shadow-sm">
          {(error || notice) && (
            <p role="alert" className={`mb-5 border-l-4 px-3 py-2 text-sm ${error ? "border-rose-700 bg-rose-50 text-rose-900" : "border-sky-700 bg-sky-50 text-sky-950"}`}>
              {error || notice}
            </p>
          )}
          <label htmlFor="officer-email" className="block font-semibold text-slate-900">Official email</label>
          <input id="officer-email" type="email" autoComplete="username" required autoFocus
            value={email} onChange={(event) => setEmail(event.target.value)}
            className="mt-1 mb-4 block w-full rounded-md border-2 border-slate-400 px-3 py-2.5" />
          <label htmlFor="officer-password" className="block font-semibold text-slate-900">Password</label>
          <input id="officer-password" type="password" autoComplete="current-password" required
            value={password} onChange={(event) => setPassword(event.target.value)}
            className="mt-1 block w-full rounded-md border-2 border-slate-400 px-3 py-2.5" />
          <button type="submit" disabled={busy}
            className="mt-6 inline-flex w-full items-center justify-center rounded-md bg-navy-800 px-5 py-3 font-semibold text-white shadow-sm hover:bg-navy-900 disabled:cursor-not-allowed disabled:bg-slate-400">
            {busy ? "Signing in…" : "Sign in"}
          </button>
          <p className="mt-4 text-sm text-slate-600">
            Accounts are created by your administrator. If you have forgotten your password, ask them to reset it.
          </p>
        </form>
      </div>
    </main>
  );
}
