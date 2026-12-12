"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { categoryColors, categoryLabels, statusStyle } from "../../categories";
import {
  api,
  API_URL,
  assignsWards,
  formatWhen,
  SignedOut,
  useOfficer,
  worksTickets,
  type Landmark,
  type Reporter,
  type TicketDetail,
} from "../../officer";
import OfficerSignIn, { type Officer } from "../../officer-sign-in";
import RoleNotice from "../../role-notice";
import { useWardList, WardPicker } from "../../ward-picker";
import { DueText, PriorityBadge } from "../../ticket-badges";
import { StatusPanel, TicketHistory } from "../../ticket-lifecycle";
import { wardLabel, type WardIdentity } from "../../ward-label";

const TicketMap = dynamic(() => import("../../ticket-map"), {
  ssr: false,
  loading: () => <p role="status" className="py-10 text-center text-slate-600">Loading map…</p>,
});

const languages: Record<string, string> = {
  "hi-IN": "Hindi", "en-IN": "English", "kn-IN": "Kannada", "ta-IN": "Tamil", "te-IN": "Telugu",
  "ml-IN": "Malayalam", "bn-IN": "Bengali", "mr-IN": "Marathi",
};

export default function TicketPage() {
  const { id } = useParams<{ id: string }>();
  const { officer, notice, expired, signedIn, signOut } = useOfficer();
  const [ticket, setTicket] = useState<TicketDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setTicket(await api<TicketDetail>(`/tickets/${encodeURIComponent(id)}`));
      setError(null);
    } catch (e) {
      if (e instanceof SignedOut) expired();
      else setError(e instanceof Error ? e.message : String(e));
    }
  }, [id, expired]);

  useEffect(() => {
    if (officer && worksTickets(officer.role)) void load();
  }, [officer, load]);

  if (officer === undefined) {
    return <main className="mx-auto max-w-6xl px-4 py-16 text-center text-slate-600 sm:px-6"><p role="status">Checking your sign-in…</p></main>;
  }
  if (officer === null) return <OfficerSignIn apiUrl={API_URL} notice={notice} onSignedIn={signedIn} />;
  if (!worksTickets(officer.role)) {
    return <RoleNotice officer={officer} what="Tickets are handled by ward officers" href="/callbacks" linkText="Go to the callbacks queue" onSignOut={() => void signOut()} />;
  }

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <Link href="/" className="text-sm font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">← All tickets</Link>
      {error && (
        <div role="alert" className="mt-4 border-l-4 border-rose-700 bg-rose-50 px-4 py-3 text-rose-900">
          {error === "ticket not found" ? "This ticket does not exist, or it is outside your wards." : `The ticket could not be loaded: ${error}`}
        </div>
      )}
      {!ticket && !error && <p role="status" className="py-16 text-center text-slate-600">Loading the ticket…</p>}
      {ticket && <TicketView ticket={ticket} officer={officer} onChanged={setTicket} onReload={load} onSignedOut={expired} />}
    </main>
  );
}

function TicketView({
  ticket,
  officer,
  onChanged,
  onReload,
  onSignedOut,
}: {
  ticket: TicketDetail;
  officer: Officer;
  onChanged: (t: TicketDetail) => void;
  onReload: () => Promise<void>;
  onSignedOut: () => void;
}) {
  const status = statusStyle(ticket.status);
  const [version, setVersion] = useState(0);
  const reload = useCallback(async () => {
    await onReload();
    setVersion((v) => v + 1);
  }, [onReload]);
  const place = ticket.landmark_name || ticket.place_text;
  return (
    <>
      <header className="mt-4 border-b border-slate-300 pb-5">
        <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">Ticket</p>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="font-mono text-3xl font-bold tracking-tight text-navy-950">{ticket.number}</h1>
          <PriorityBadge ticket={ticket} />
          <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${status.className}`}>{status.label}</span>
        </div>
        {ticket.summary_en && <p className="mt-3 max-w-3xl text-lg text-slate-800">{ticket.summary_en}</p>}
      </header>

      <dl className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Fact label="Problem">
          <span className="flex items-center gap-2">
            <span aria-hidden className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: categoryColors[ticket.category] ?? categoryColors.other }} />
            {categoryLabels[ticket.category] ?? ticket.category}
          </span>
        </Fact>
        <Fact label="Department">{ticket.department ?? <span className="text-slate-500">Not routed</span>}</Fact>
        <Fact label="Deadline">
          <DueText deadline={ticket.deadline_at} />
          {ticket.deadline_at && <span className="block text-xs text-slate-500">{formatWhen(ticket.deadline_at)}</span>}
        </Fact>
        <Fact label="Reported by">
          {ticket.reporter_count} {ticket.reporter_count === 1 ? "person" : "people"}
          <span className="block text-xs text-slate-500">First on {formatWhen(ticket.created_at)}</span>
        </Fact>
      </dl>

      <StatusPanel ticketId={ticket.id} status={ticket.status} onChanged={reload} onSignedOut={onSignedOut} />

      <div className="mt-8 grid gap-8 lg:grid-cols-[1fr_1.1fr]">
        <section aria-labelledby="reporters-heading">
          <h2 id="reporters-heading" className="text-xl font-semibold text-navy-950">What callers said</h2>
          <ol className="mt-3 space-y-3">
            {ticket.reporters.map((r, i) => (
              <ReporterCard key={r.complaint_id} reporter={r} index={i + 1} onSignedOut={onSignedOut} />
            ))}
          </ol>
        </section>

        <section aria-labelledby="place-heading">
          <h2 id="place-heading" className="text-xl font-semibold text-navy-950">Location</h2>
          {ticket.needs_review && (
            <p className="mt-3 border-l-4 border-saffron bg-amber-50 px-4 py-3 text-sm text-amber-950">
              <strong>This ticket needs a place.</strong>{" "}
              {place ? <>The caller said “{place}”, which could not be pinned down exactly.</> : "The caller did not name a place."}{" "}
              Listen to the call, then choose the landmark or drop a pin below.
            </p>
          )}
          <p className="mt-3 text-slate-800">
            {place ?? <span className="text-slate-500">No place given</span>}
          </p>
          <WardPanel ticket={ticket} canAssign={assignsWards(officer.role)} onSignedOut={onSignedOut}
            onChanged={async () => { onChanged(await api<TicketDetail>(`/tickets/${encodeURIComponent(ticket.id)}`)); setVersion((v) => v + 1); }} />
          <LocationFixer ticket={ticket} onChanged={(t) => { onChanged(t); setVersion((v) => v + 1); }} onSignedOut={onSignedOut} />
        </section>
      </div>

      <TicketHistory ticketId={ticket.id} version={version} onSignedOut={onSignedOut} />
    </>
  );
}

const wardSources: Record<string, string> = {
  auto: "from the caller's device location or map pin",
  landmark: "from the landmark the caller named",
  officer: "set by an officer",
};

function WardPanel({
  ticket,
  canAssign,
  onChanged,
  onSignedOut,
}: {
  ticket: TicketDetail;
  canAssign: boolean;
  onChanged: () => Promise<void>;
  onSignedOut: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [changing, setChanging] = useState(false);
  const wards = useWardList(onSignedOut);
  const suggested = ticket.suggested_wards ?? [];

  const assign = async (ward: WardIdentity) => {
    setBusy(true);
    setMessage(null);
    try {
      await api(`/tickets/${encodeURIComponent(ticket.id)}/ward`, {
        method: "PATCH",
        body: JSON.stringify({ corporation: ward.corporation, number: ward.number }),
      });
      await onChanged();
      setChanging(false);
      setMessage({ ok: true, text: `Assigned to ${wardLabel(ward)}. Its ward officers can now see this ticket.` });
    } catch (e) {
      if (e instanceof SignedOut) onSignedOut();
      else setMessage({ ok: false, text: `Could not assign the ward: ${e instanceof Error ? e.message : e}` });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`mt-3 rounded-md border px-4 py-3 text-sm ${ticket.ward ? "border-slate-200 bg-white" : "border-saffron bg-amber-50"}`}>
      {ticket.ward ? (
        <p className="text-slate-800">
          <strong className="text-navy-950">{wardLabel(ticket.ward)}</strong>
          {ticket.ward_source && <span className="block text-slate-500">Ward {wardSources[ticket.ward_source] ?? ""}</span>}
        </p>
      ) : (
        <p className="text-amber-950">
          <strong>No ward yet.</strong> Ward officers cannot see this ticket until it has one.
          {canAssign ? " Assign it below, or drop a pin on the map." : ""}
        </p>
      )}
      {canAssign && !ticket.ward && suggested.length > 0 && (
        <div className="mt-3">
          <p className="font-semibold text-slate-900">From the place the caller named:</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {suggested.map((w) => (
              <button key={`${w.corporation}-${w.number}`} type="button" disabled={busy} onClick={() => void assign(w)}
                className="rounded-md border border-navy-700 bg-white px-3 py-1.5 font-semibold text-navy-800 hover:bg-navy-50 disabled:opacity-60">
                Assign {wardLabel(w)}
              </button>
            ))}
          </div>
        </div>
      )}
      {canAssign && (ticket.ward && !changing ? (
        <button type="button" onClick={() => setChanging(true)} className="mt-2 font-semibold text-navy-700 underline underline-offset-4">
          Move to another ward
        </button>
      ) : (
        <div className="mt-3">
          <p className="mb-2 font-semibold text-slate-900">{ticket.ward ? "Move to another ward:" : "Or choose any ward:"}</p>
          <WardPicker wards={wards} busy={busy} onPick={(w) => void assign(w)} idPrefix="ticket-ward" />
        </div>
      ))}
      {message && (
        <p role="status" className={`mt-3 border-l-4 px-3 py-2 ${message.ok ? "border-tricolour-green bg-emerald-50 text-emerald-950" : "border-rose-700 bg-rose-50 text-rose-900"}`}>
          {message.text}
        </p>
      )}
    </div>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="rounded-md border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <dt className="text-sm text-slate-600">{label}</dt>
      <dd className="mt-1 font-semibold text-navy-950">{children}</dd>
    </div>
  );
}

function ReporterCard({ reporter, index, onSignedOut }: { reporter: Reporter; index: number; onSignedOut: () => void }) {
  const [audio, setAudio] = useState<string | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");

  const listen = async () => {
    setState("loading");
    try {
      // A 5-minute signed link; the audio element streams it straight from the API.
      const link = await api<{ url: string }>(`/recordings/${encodeURIComponent(reporter.complaint_id)}/url`);
      setAudio(link.url);
      setState("idle");
    } catch (e) {
      if (e instanceof SignedOut) onSignedOut();
      else setState("error");
    }
  };

  return (
    <li className="rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm text-slate-600">
        <span><strong className="text-navy-950">Caller {index}</strong> · {reporter.caller} · {languages[reporter.lang] ?? reporter.lang}</span>
        <span>{formatWhen(reporter.created_at)}</span>
      </div>
      {reporter.injury && <p className="mt-1 text-sm font-semibold text-rose-800">Reported an injury</p>}
      <blockquote className="mt-2 border-l-4 border-slate-300 pl-3 text-slate-900">{reporter.transcript || <span className="text-slate-500">No transcript</span>}</blockquote>
      {reporter.landmark_text && <p className="mt-2 text-sm text-slate-600">Place in their words: “{reporter.landmark_text}”</p>}
      <div className="mt-3">
        {!reporter.has_recording ? (
          <p className="text-sm text-slate-500">No recording (filed from the web page or before recordings started).</p>
        ) : audio ? (
          <audio controls autoPlay src={audio} className="w-full" aria-label={`Recording from caller ${index}`} />
        ) : (
          <button type="button" onClick={() => void listen()} disabled={state === "loading"}
            className="rounded-md border border-navy-700 px-3 py-1.5 text-sm font-semibold text-navy-800 hover:bg-navy-50 disabled:opacity-60">
            {state === "loading" ? "Getting the recording…" : "▶ Listen to the call"}
          </button>
        )}
        {state === "error" && <p role="alert" className="mt-2 text-sm text-rose-800">The recording could not be loaded. Try again.</p>}
      </div>
    </li>
  );
}

function LocationFixer({
  ticket,
  onChanged,
  onSignedOut,
}: {
  ticket: TicketDetail;
  onChanged: (t: TicketDetail) => void;
  onSignedOut: () => void;
}) {
  const [landmarks, setLandmarks] = useState<Landmark[]>([]);
  const [query, setQuery] = useState("");
  const [pin, setPin] = useState<{ lat: number; lng: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    api<Landmark[]>("/landmarks")
      .then(setLandmarks)
      .catch((e: unknown) => { if (e instanceof SignedOut) onSignedOut(); });
  }, [onSignedOut]);

  const chosen = useMemo(
    () => landmarks.find((l) => l.name.toLowerCase() === query.trim().toLowerCase()) ?? null,
    [landmarks, query],
  );
  const pickPin = useCallback((lat: number, lng: number) => setPin({ lat, lng }), []);

  const save = async (body: { landmark_id: number } | { lat: number; lng: number }, what: string) => {
    setBusy(true);
    setMessage(null);
    try {
      await api(`/tickets/${encodeURIComponent(ticket.id)}/location`, { method: "PATCH", body: JSON.stringify(body) });
      onChanged(await api<TicketDetail>(`/tickets/${encodeURIComponent(ticket.id)}`));
      setPin(null);
      setQuery("");
      setMessage({ ok: true, text: `Location saved: ${what}.` });
    } catch (e) {
      if (e instanceof SignedOut) onSignedOut();
      else setMessage({ ok: false, text: `Could not save the location: ${e instanceof Error ? e.message : e}` });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-4 space-y-4">
      <TicketMap tickets={[ticket]} compact onPick={pickPin} selectedPoint={pin} />
      <p className="text-sm text-slate-600">Click the map to drop a pin where the problem is.</p>

      {message && (
        <p role="status" className={`border-l-4 px-3 py-2 text-sm ${message.ok ? "border-tricolour-green bg-emerald-50 text-emerald-950" : "border-rose-700 bg-rose-50 text-rose-900"}`}>
          {message.text}
        </p>
      )}

      {pin && (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-slate-200 bg-white p-3 text-sm">
          <span>Pin at {pin.lat.toFixed(5)}, {pin.lng.toFixed(5)}</span>
          <button type="button" disabled={busy} onClick={() => void save(pin, "map pin")}
            className="rounded-md bg-navy-800 px-3 py-1.5 font-semibold text-white hover:bg-navy-900 disabled:bg-slate-400">
            Save this pin
          </button>
          <button type="button" onClick={() => setPin(null)} className="font-semibold text-navy-700 underline underline-offset-4">Cancel</button>
        </div>
      )}

      <form className="rounded-md border border-slate-200 bg-white p-3 text-sm"
        onSubmit={(event) => { event.preventDefault(); if (chosen) void save({ landmark_id: chosen.id }, chosen.name); }}>
        <label htmlFor="landmark" className="block font-semibold text-slate-900">Or choose a known landmark</label>
        <div className="mt-1 flex flex-wrap gap-2">
          <input id="landmark" list="landmark-options" value={query} onChange={(event) => setQuery(event.target.value)}
            placeholder="Start typing: Sony World, Majestic…" autoComplete="off"
            className="min-w-56 flex-1 rounded-md border-2 border-slate-400 px-3 py-2" />
          <datalist id="landmark-options">
            {landmarks.map((l) => <option key={l.id} value={l.name}>{l.kind === "area" ? "Area" : "Landmark"}</option>)}
          </datalist>
          <button type="submit" disabled={busy || !chosen}
            className="rounded-md bg-navy-800 px-3 py-2 font-semibold text-white hover:bg-navy-900 disabled:bg-slate-400">
            Save landmark
          </button>
        </div>
        <p className="mt-2 text-slate-600">
          {query && !chosen ? "Pick a name from the list." : "The caller's words for this place are remembered, so the next caller who says them is placed automatically."}
        </p>
      </form>
    </div>
  );
}
