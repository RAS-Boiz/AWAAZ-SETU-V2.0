"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, API_URL, formatWhen, SignedOut, useOfficer, worksCallbacks } from "../officer";
import OfficerSignIn from "../officer-sign-in";
import RoleNotice from "../role-notice";

// The voice agent's human fallback: it told each caller "our staff will call you within
// 30 minutes". Mirrors CallbackItem in contracts/awaaz_contracts/models.py.
type Callback = {
  id: string;
  session_id: string;
  caller_phone: string | null;
  reason:
    | "not_understood"
    | "silence"
    | "corrections"
    | "system_error"
    | "too_long"
    | "place_unclear"
    | "noisy_line";
  transcript: string | null;
  status: "pending" | "done";
  created_at: string;
  due_at: string;
  ticket_id: string | null;
  ticket_number: string | null;
  done_at: string | null;
  done_by: string | null;
  note: string | null;
};

const reasons: Record<Callback["reason"], string> = {
  not_understood: "Agent could not understand",
  silence: "Caller went silent",
  corrections: "Read-back still wrong after 2 corrections",
  system_error: "System was slow or down",
  too_long: "Call ran too long",
  place_unclear: "Exact place not found",
  noisy_line: "Line too noisy",
};

const POLL_MS = 10_000;

function minutesLeft(due: string, now: number) {
  return Math.round((new Date(due).getTime() - now) / 60_000);
}

export default function CallbacksPage() {
  const { officer, notice, signOut, expired, signedIn } = useOfficer();
  const [status, setStatus] = useState<"pending" | "done">("pending");
  const [items, setItems] = useState<Callback[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});

  const load = useCallback(
    (signal?: AbortSignal) =>
      api<Callback[]>(`/callbacks?status=${status}`, { signal })
        .then((data) => { setItems(data); setError(null); setNow(Date.now()); })
        .catch((e: unknown) => {
          if (signal?.aborted) return;
          if (e instanceof SignedOut) { setItems([]); expired(); return; }
          setError(e instanceof Error ? e.message : String(e));
        }),
    [status, expired],
  );

  useEffect(() => {
    if (!officer || !worksCallbacks(officer.role)) return;
    const controller = new AbortController();
    void load(controller.signal);
    const t = setInterval(() => void load(controller.signal), POLL_MS);
    return () => { controller.abort(); clearInterval(t); };
  }, [officer, load]);

  async function markDone(item: Callback) {
    setBusy(item.id);
    try {
      await api<Callback>(`/callbacks/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: "done", note: notes[item.id] ?? null }),
      });
      await load();
    } catch (e) {
      if (e instanceof SignedOut) expired();
      else setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  if (officer === undefined) {
    return <main className="mx-auto max-w-6xl px-4 py-16 text-center text-slate-600 sm:px-6"><p role="status">Checking your sign-in…</p></main>;
  }
  if (officer === null) {
    return <OfficerSignIn apiUrl={API_URL} notice={notice} onSignedIn={signedIn} />;
  }
  if (!worksCallbacks(officer.role)) {
    return <RoleNotice officer={officer} what="Callbacks are handled by the helpdesk" href="/" linkText="Go to your tickets" onSignOut={() => void signOut()} />;
  }

  const overdue = status === "pending" ? items.filter((i) => minutesLeft(i.due_at, now) < 0).length : 0;

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-md border border-slate-200 bg-white px-4 py-2 text-sm shadow-sm">
        <Link href="/" className="font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">← All tickets</Link>
        <p className="text-slate-700">
          Signed in as <strong className="text-navy-950">{officer.name}</strong>{" "}
          <button type="button" onClick={() => void signOut()} className="ml-2 font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">Sign out</button>
        </p>
      </div>

      <div className="mb-6 border-b border-slate-300 pb-5">
        <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">Officer workspace</p>
        <h1 className="mt-1 text-3xl font-bold tracking-tight text-navy-950">Callbacks</h1>
        <p className="mt-2 text-slate-600">
          Calls the voice agent handed to a person. Each caller was told: “our staff will call you within 30 minutes.”
        </p>
      </div>

      {error && (
        <div role="alert" className="mb-6 border-l-4 border-rose-700 bg-rose-50 px-4 py-3 text-rose-900">
          <p className="font-semibold">The callback list cannot be loaded.</p>
          <p className="text-sm">Details: {error}</p>
        </div>
      )}

      <div className="mb-4 flex flex-wrap items-center gap-4 text-sm">
        <div className="inline-flex rounded-md border border-navy-700 p-0.5" role="group" aria-label="Which callbacks">
          {([["pending", "To call"], ["done", "Done"]] as const).map(([value, label]) => (
            <button key={value} type="button" aria-pressed={status === value} onClick={() => setStatus(value)}
              className={`rounded px-4 py-1.5 font-semibold ${status === value ? "bg-navy-800 text-white" : "text-navy-800 hover:bg-navy-50"}`}>
              {label}
            </button>
          ))}
        </div>
        {status === "pending" && (
          <p role="status" className={overdue ? "font-semibold text-rose-800" : "text-slate-600"}>
            {items.length} to call{overdue ? ` · ${overdue} past the 30 minutes` : ""}
          </p>
        )}
      </div>

      {items.length === 0 ? (
        <p className="rounded-md border border-dashed border-slate-300 bg-white px-4 py-10 text-center text-slate-600">
          {status === "pending" ? "No one is waiting for a callback." : "No callbacks done yet."}
        </p>
      ) : (
        <ul className="space-y-3">
          {items.map((item) => {
            const left = minutesLeft(item.due_at, now);
            return (
              <li key={item.id} className={`rounded-md border bg-white p-4 shadow-sm ${status === "pending" && left < 0 ? "border-rose-400" : "border-slate-200"}`}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="text-lg font-bold text-navy-950">
                      {item.caller_phone
                        ? <a href={`tel:${item.caller_phone.replace(/[^\d+]/g, "")}`} className="underline underline-offset-4">{item.caller_phone}</a>
                        : "Number unknown"}
                    </p>
                    <p className="text-sm text-slate-700">{reasons[item.reason]} · {formatWhen(item.created_at)}</p>
                    {item.ticket_id && item.ticket_number && (
                      <p className="text-sm">
                        Saved for review as{" "}
                        <Link href={`/tickets/${item.ticket_id}`} className="font-semibold text-navy-800 underline underline-offset-4">{item.ticket_number}</Link>
                      </p>
                    )}
                  </div>
                  {status === "pending" ? (
                    <p className={`rounded px-2 py-1 text-sm font-semibold ${left < 0 ? "bg-rose-700 text-white" : left <= 10 ? "bg-amber-100 text-amber-950" : "bg-slate-100 text-slate-700"}`}>
                      {left < 0 ? `${-left} min overdue` : `Call within ${left} min`}
                    </p>
                  ) : (
                    <p className="text-sm text-slate-600">Done by {item.done_by ?? "—"}{item.done_at ? `, ${formatWhen(item.done_at)}` : ""}</p>
                  )}
                </div>
                {item.transcript && (
                  <p lang="hi" className="mt-3 rounded bg-slate-50 px-3 py-2 text-sm text-slate-800">“{item.transcript}”</p>
                )}
                {status === "done" && item.note && <p className="mt-2 text-sm text-slate-700">Note: {item.note}</p>}
                {status === "pending" && (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <label className="sr-only" htmlFor={`note-${item.id}`}>Note</label>
                    <input id={`note-${item.id}`} value={notes[item.id] ?? ""} placeholder="Note (optional): what the caller said"
                      onChange={(e) => setNotes((n) => ({ ...n, [item.id]: e.target.value }))}
                      className="min-w-64 flex-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm" />
                    <button type="button" disabled={busy === item.id} onClick={() => void markDone(item)}
                      className="rounded-md bg-navy-800 px-4 py-1.5 text-sm font-semibold text-white hover:bg-navy-900 disabled:opacity-60">
                      {busy === item.id ? "Saving…" : "Mark as called"}
                    </button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </main>
  );
}
