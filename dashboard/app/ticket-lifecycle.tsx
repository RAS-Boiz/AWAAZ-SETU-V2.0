"use client";

// Status changes and history for one ticket. The transition rules and note codes mirror
// contracts/awaaz_contracts/models.py (ALLOWED_TRANSITIONS, NoteCode); the API enforces them.
import { useCallback, useEffect, useRef, useState } from "react";
import { statusStyle } from "./categories";
import { api, API_URL, formatWhen, SignedOut } from "./officer";

export type TicketStatus =
  | "new" | "acknowledged" | "in_progress" | "resolved" | "closed" | "reopened" | "rejected";

const nextStatuses: Record<TicketStatus, TicketStatus[]> = {
  new: ["acknowledged", "in_progress", "rejected"],
  acknowledged: ["in_progress", "rejected"],
  in_progress: ["resolved"],
  resolved: ["closed", "reopened"],
  reopened: ["in_progress", "resolved"],
  closed: ["reopened"],
  rejected: [],
};

const actionLabels: Record<TicketStatus, string> = {
  new: "New",
  acknowledged: "Acknowledge",
  in_progress: "Start work",
  resolved: "Mark resolved",
  closed: "Close",
  reopened: "Reopen",
  rejected: "Reject",
};

export const noteLabels: Record<string, string> = {
  crew_assigned: "Crew assigned",
  work_started: "Work started",
  material_awaited: "Waiting for material",
  waiting_other_department: "Waiting for another department",
  fixed: "Fixed",
  fixed_temporarily: "Fixed temporarily",
  duplicate: "Duplicate of another ticket",
  not_civic_issue: "Not a civic issue",
  cannot_locate: "Cannot find the place",
  citizens_confirmed: "Citizens confirmed the fix",
  citizens_disputed: "Citizens say it is not fixed",
  other: "Other (write a note)",
};

const notesFor: Record<TicketStatus, string[]> = {
  new: [],
  acknowledged: ["crew_assigned", "waiting_other_department", "other"],
  in_progress: ["work_started", "crew_assigned", "material_awaited", "waiting_other_department", "other"],
  resolved: ["fixed", "fixed_temporarily", "other"],
  closed: ["citizens_confirmed", "other"],
  reopened: ["citizens_disputed", "other"],
  rejected: ["duplicate", "not_civic_issue", "cannot_locate", "other"],
};

type TicketEvent = {
  id: number;
  kind: "created" | "reporter_joined" | "status_changed" | "priority_changed" | "location_set" | "citizen_notified" | "ward_set";
  created_at: string;
  actor_kind: "officer" | "system" | "citizen";
  actor_name: string | null;
  from_status: TicketStatus | null;
  to_status: TicketStatus | null;
  note_code: string | null;
  note: string | null;
  has_photo: boolean;
  photo_url: string | null;
  data: Record<string, unknown>;
};

function isStatus(value: string): value is TicketStatus {
  return value in nextStatuses;
}

export function StatusPanel({
  ticketId,
  status,
  onChanged,
  onSignedOut,
}: {
  ticketId: string;
  status: string;
  onChanged: () => Promise<void>;
  onSignedOut: () => void;
}) {
  const current: TicketStatus = isStatus(status) ? status : "new";
  const [target, setTarget] = useState<TicketStatus | null>(null);
  const [noteCode, setNoteCode] = useState("");
  const [note, setNote] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const choose = (next: TicketStatus) => {
    setTarget(next);
    setNoteCode(notesFor[next][0] ?? "");
    setNote("");
    setPhoto(null);
    setMessage(null);
  };

  const submit = async () => {
    if (!target) return;
    setBusy(true);
    setMessage(null);
    try {
      let photo_key: string | undefined;
      if (photo) {
        const form = new FormData();
        form.append("file", photo);
        const r = await fetch(`${API_URL}/tickets/${encodeURIComponent(ticketId)}/photos`, {
          method: "POST", body: form, credentials: "include",
        });
        if (r.status === 401) throw new SignedOut();
        const body = (await r.json().catch(() => ({}))) as { photo_key?: string; detail?: unknown };
        if (!r.ok || !body.photo_key) {
          throw new Error(typeof body.detail === "string" ? body.detail : `Photo upload failed (HTTP ${r.status})`);
        }
        photo_key = body.photo_key;
      }
      await api(`/tickets/${encodeURIComponent(ticketId)}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: target, note_code: noteCode, note: note.trim() || null, photo_key }),
      });
      setMessage({ ok: true, text: `Status changed to ${statusStyle(target).label.toLowerCase()}.` });
      setTarget(null);
      await onChanged();
    } catch (e) {
      if (e instanceof SignedOut) onSignedOut();
      else setMessage({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  const needsPhoto = target === "resolved";
  const needsNote = noteCode === "other";
  const ready = !!target && !!noteCode && (!needsPhoto || !!photo) && (!needsNote || !!note.trim());

  return (
    <section aria-labelledby="status-heading" className="mt-6 rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <h2 id="status-heading" className="text-lg font-semibold text-navy-950">Update the status</h2>
      {nextStatuses[current].length === 0 ? (
        <p className="mt-2 text-sm text-slate-600">This ticket is {statusStyle(current).label.toLowerCase()} and cannot change any more.</p>
      ) : (
        <div className="mt-3 flex flex-wrap gap-2">
          {nextStatuses[current].map((next) => (
            <button key={next} type="button" onClick={() => choose(next)} aria-pressed={target === next}
              className={`rounded-md border px-3 py-1.5 text-sm font-semibold ${target === next ? "border-navy-800 bg-navy-800 text-white" : "border-navy-700 text-navy-800 hover:bg-navy-50"}`}>
              {actionLabels[next]}
            </button>
          ))}
        </div>
      )}

      {target && (
        <form className="mt-4 space-y-3 text-sm" onSubmit={(event) => { event.preventDefault(); if (ready) void submit(); }}>
          <div>
            <label htmlFor="note-code" className="block font-semibold text-slate-900">Reason</label>
            <select id="note-code" value={noteCode} onChange={(event) => setNoteCode(event.target.value)}
              className="mt-1 w-full rounded-md border-2 border-slate-400 px-3 py-2 sm:w-auto">
              {notesFor[target].map((code) => <option key={code} value={code}>{noteLabels[code]}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="note" className="block font-semibold text-slate-900">
              Note {needsNote ? "(required)" : "(optional)"}
            </label>
            <textarea id="note" value={note} onChange={(event) => setNote(event.target.value)} maxLength={1000} rows={2}
              className="mt-1 w-full rounded-md border-2 border-slate-400 px-3 py-2" />
          </div>
          {(needsPhoto || target === "in_progress") && (
            <PhotoPicker photo={photo} onChange={setPhoto} required={needsPhoto} />
          )}
          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" disabled={!ready || busy}
              className="rounded-md bg-navy-800 px-4 py-2 font-semibold text-white hover:bg-navy-900 disabled:bg-slate-400">
              {busy ? "Saving…" : `${actionLabels[target]}`}
            </button>
            <button type="button" onClick={() => setTarget(null)} className="font-semibold text-navy-700 underline underline-offset-4">Cancel</button>
          </div>
        </form>
      )}

      {message && (
        <p role={message.ok ? "status" : "alert"} className={`mt-3 border-l-4 px-3 py-2 text-sm ${message.ok ? "border-tricolour-green bg-emerald-50 text-emerald-950" : "border-rose-700 bg-rose-50 text-rose-900"}`}>
          {message.text}
        </p>
      )}
    </section>
  );
}

/** Verify calls: queued when resolved, each attempt, the citizen's answer, or giving up. */
function describeCall(data: Record<string, unknown>): string {
  switch (data.stage) {
    case "queued": {
      const n = Number(data.citizens ?? 0);
      return n === 0
        ? "No one to call back (no caller phone numbers on this ticket)"
        : `Calling ${n} ${n === 1 ? "person" : "people"} to check the fix`;
    }
    case "calling":
      return `Calling a reporter (attempt ${String(data.attempt ?? 1)})`;
    case "answered":
      return data.response === "confirmed" ? "A reporter confirmed it is fixed (pressed 1)" : "A reporter said it is not fixed (pressed 2)";
    case "failed":
      return `A reporter could not be reached after ${String(data.attempts ?? "")} calls`;
    default:
      return "Citizen contacted";
  }
}

function describe(e: TicketEvent): string {
  switch (e.kind) {
    case "created":
      return "Ticket created from the first report";
    case "reporter_joined":
      return `Another person reported it (${String(e.data.reporter_count ?? "")} in total)`;
    case "priority_changed":
      return `Priority changed from ${String(e.data.from)} to ${String(e.data.to)}`;
    case "location_set":
      return "Location set by an officer";
    case "ward_set": {
      const to = e.data.to as { corporation?: string; number?: number; name?: string } | undefined;
      return to ? `Assigned to ward ${String(to.number)} · ${String(to.name)} (Bengaluru ${String(to.corporation)})` : "Ward assigned";
    }
    case "citizen_notified":
      return describeCall(e.data);
    case "status_changed":
      return `${statusStyle(e.from_status ?? "new").label} → ${statusStyle(e.to_status ?? "new").label}`;
  }
}

export function TicketHistory({
  ticketId,
  version,
  onSignedOut,
}: {
  ticketId: string;
  version: number;
  onSignedOut: () => void;
}) {
  const [events, setEvents] = useState<TicketEvent[] | null>(null);
  const [error, setError] = useState(false);

  const load = useCallback(async () => {
    try {
      setEvents(await api<TicketEvent[]>(`/tickets/${encodeURIComponent(ticketId)}/events`));
      setError(false);
    } catch (e) {
      if (e instanceof SignedOut) onSignedOut();
      else setError(true);
    }
  }, [ticketId, onSignedOut]);

  useEffect(() => {
    void load();
  }, [load, version]);

  return (
    <section aria-labelledby="history-heading" className="mt-8">
      <h2 id="history-heading" className="text-xl font-semibold text-navy-950">History</h2>
      {error && <p role="alert" className="mt-2 text-sm text-rose-800">The history could not be loaded.</p>}
      {events && events.length === 0 && (
        <p className="mt-2 text-sm text-slate-600">No history yet. Tickets filed before history started only show changes made from now on.</p>
      )}
      {events && events.length > 0 && (
        <ol className="mt-3 space-y-2 border-l-2 border-slate-300 pl-4">
          {events.map((e) => (
            <li key={e.id} className="text-sm">
              <p className="font-semibold text-navy-950">{describe(e)}</p>
              <p className="text-slate-600">
                {formatWhen(e.created_at)} · {e.actor_kind === "officer" ? e.actor_name ?? "An officer" : e.actor_kind === "citizen" ? "Citizen" : "System"}
                {e.note_code && <> · {noteLabels[e.note_code] ?? e.note_code}</>}
              </p>
              {e.note && <p className="mt-1 text-slate-800">“{e.note}”</p>}
              {e.photo_url && (
                <a href={e.photo_url} target="_blank" rel="noreferrer" className="mt-2 inline-block">
                  {/* eslint-disable-next-line @next/next/no-img-element -- signed API link, not a static asset */}
                  <img src={e.photo_url} alt="Photo the officer uploaded" className="h-32 rounded-md border border-slate-300 object-cover" />
                </a>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
const PHOTO_MAX_BYTES = 8 * 1024 * 1024;

/** Upload a photo from the device (files or gallery) or take one with the camera. */
function PhotoPicker({
  photo,
  onChange,
  required,
}: {
  photo: File | null;
  onChange: (photo: File | null) => void;
  required: boolean;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const cameraInput = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!photo) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(photo);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [photo]);

  const pick = (file: File | undefined) => {
    if (!file) return;
    if (!PHOTO_TYPES.includes(file.type)) {
      setError("Please choose a JPEG, PNG or WebP photo.");
      return;
    }
    if (file.size > PHOTO_MAX_BYTES) {
      setError(`This photo is ${(file.size / 1024 / 1024).toFixed(1)} MB. Please choose one under 8 MB.`);
      return;
    }
    setError(null);
    onChange(file);
  };

  const buttonClass =
    "inline-flex items-center gap-2 rounded-md border-2 border-navy-700 bg-white px-3 py-1.5 font-semibold text-navy-800 hover:bg-navy-50";

  return (
    <div>
      <p id="photo-label" className="font-semibold text-slate-900">
        Photo {required ? "of the fixed problem (required)" : "(optional)"}
      </p>
      {/* Hidden inputs: the buttons below open them. The camera one asks phones for the camera. */}
      <input ref={fileInput} type="file" accept={PHOTO_TYPES.join(",")} className="hidden" aria-hidden tabIndex={-1}
        onChange={(event) => { pick(event.target.files?.[0]); event.target.value = ""; }} />
      <input ref={cameraInput} type="file" accept={PHOTO_TYPES.join(",")} capture="environment" className="hidden"
        aria-hidden tabIndex={-1}
        onChange={(event) => { pick(event.target.files?.[0]); event.target.value = ""; }} />
      <div className="mt-1 flex flex-wrap items-center gap-2" role="group" aria-labelledby="photo-label">
        <button type="button" onClick={() => fileInput.current?.click()} className={buttonClass}>
          <UploadIcon /> {photo ? "Choose another photo" : "Upload photo"}
        </button>
        <button type="button" onClick={() => cameraInput.current?.click()} className={buttonClass}>
          <CameraIcon /> Take photo
        </button>
      </div>
      {photo && (
        <div className="mt-2 flex items-center gap-3">
          {preview && (
            // eslint-disable-next-line @next/next/no-img-element -- a local preview of the chosen file
            <img src={preview} alt="The photo you chose" className="h-20 w-20 rounded-md border border-slate-300 object-cover" />
          )}
          <div className="min-w-0">
            <p className="truncate text-slate-800">{photo.name}</p>
            <p className="text-slate-500">{(photo.size / 1024 / 1024).toFixed(1)} MB</p>
            <button type="button" onClick={() => onChange(null)} className="font-semibold text-rose-700 underline underline-offset-4">
              Remove
            </button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="mt-1 text-rose-700">{error}</p>}
      <p className="mt-1 text-slate-500">JPEG, PNG or WebP, under 8 MB.</p>
    </div>
  );
}

function UploadIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path strokeLinecap="round" strokeLinejoin="round" d="M12 16V4m0 0-4 4m4-4 4 4M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
    </svg>
  );
}

function CameraIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path strokeLinecap="round" strokeLinejoin="round" d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1Z" />
      <circle cx="12" cy="13" r="3.5" />
    </svg>
  );
}
