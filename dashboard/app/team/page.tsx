"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, API_URL, roleLabels, SignedOut, useOfficer } from "../officer";
import OfficerSignIn, { type Officer, type Role } from "../officer-sign-in";
import RoleNotice from "../role-notice";
import { shortWard, useWardList, WardPicker } from "../ward-picker";
import type { WardIdentity } from "../ward-label";

const roleHelp: Record<Role, string> = {
  admin: "Everything, and manages this team",
  supervisor: "Every ward; assigns tickets to wards",
  ward_officer: "Only the tickets in their wards",
  callback_agent: "Only the callbacks queue",
};

const sameWard = (a: WardIdentity, b: WardIdentity) => a.corporation === b.corporation && a.number === b.number;

export default function TeamPage() {
  const { officer, notice, signOut, expired, signedIn } = useOfficer();
  const [team, setTeam] = useState<Officer[]>([]);
  const [error, setError] = useState<string | null>(null);
  const wards = useWardList(expired);

  const load = useCallback(async () => {
    try {
      setTeam(await api<Officer[]>("/officers"));
      setError(null);
    } catch (e) {
      if (e instanceof SignedOut) expired();
      else setError(e instanceof Error ? e.message : String(e));
    }
  }, [expired]);

  useEffect(() => {
    if (officer?.role === "admin") void load();
  }, [officer, load]);

  if (officer === undefined) {
    return <main className="mx-auto max-w-6xl px-4 py-16 text-center text-slate-600 sm:px-6"><p role="status">Checking your sign-in…</p></main>;
  }
  if (officer === null) return <OfficerSignIn apiUrl={API_URL} notice={notice} onSignedIn={signedIn} />;
  if (officer.role !== "admin") {
    return <RoleNotice officer={officer} what="Only administrators manage the team" href="/" linkText="Go to the dashboard" onSignOut={() => void signOut()} />;
  }

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <Link href="/" className="text-sm font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">← All tickets</Link>
      <div className="mt-4 mb-6 border-b border-slate-300 pb-5">
        <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">Administration</p>
        <h1 className="mt-1 text-3xl font-bold tracking-tight text-navy-950">Team and wards</h1>
        <p className="mt-2 max-w-3xl text-slate-600">
          Choose each officer&apos;s role and, for ward officers, the wards they look after. A ticket reaches a ward
          officer once it has a ward: from the caller&apos;s location or landmark, or assigned by a supervisor.
          Changing a role signs that officer out.
        </p>
      </div>
      {error && <p role="alert" className="mb-6 border-l-4 border-rose-700 bg-rose-50 px-4 py-3 text-rose-900">The team could not be loaded: {error}</p>}
      <ul className="space-y-4">
        {team.map((member) => (
          <TeamMember key={member.id} member={member} self={member.id === officer.id} wards={wards}
            onSaved={(saved) => setTeam((list) => list.map((m) => (m.id === saved.id ? saved : m)))} onSignedOut={expired} />
        ))}
      </ul>
      <p className="mt-6 text-sm text-slate-600">
        New accounts are created on the server: <code className="rounded bg-slate-200 px-1">python -m core_api.manage create-officer</code>.
      </p>
    </main>
  );
}

function TeamMember({
  member,
  self,
  wards,
  onSaved,
  onSignedOut,
}: {
  member: Officer;
  self: boolean;
  wards: WardIdentity[];
  onSaved: (officer: Officer) => void;
  onSignedOut: () => void;
}) {
  const [role, setRole] = useState<Role>(member.role);
  const [covered, setCovered] = useState<WardIdentity[]>(member.wards);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const dirty = role !== member.role || JSON.stringify(covered) !== JSON.stringify(member.wards);

  const save = async () => {
    setBusy(true);
    setMessage(null);
    try {
      const saved = await api<Officer>(`/officers/${member.id}`, {
        method: "PATCH",
        body: JSON.stringify({ role, wards: covered.map(({ corporation, number }) => ({ corporation, number })) }),
      });
      onSaved(saved);
      setCovered(saved.wards);
      setMessage({ ok: true, text: "Saved." });
    } catch (e) {
      if (e instanceof SignedOut) onSignedOut();
      else setMessage({ ok: false, text: `Not saved: ${e instanceof Error ? e.message : e}` });
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className={`rounded-md border border-slate-200 bg-white p-4 shadow-sm ${member.is_active ? "" : "opacity-60"}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-semibold text-navy-950">{member.name}{self && <span className="ml-2 text-sm font-normal text-slate-500">(you)</span>}</p>
          <p className="text-sm text-slate-600">{member.email}{!member.is_active && " · deactivated"}</p>
        </div>
        <label className="text-sm">
          <span className="sr-only">Role of {member.name}</span>
          <select value={role} disabled={self} onChange={(e) => setRole(e.target.value as Role)}
            className="rounded-md border border-slate-300 px-2 py-1.5 font-semibold">
            {(Object.keys(roleLabels) as Role[]).map((r) => <option key={r} value={r}>{roleLabels[r]}</option>)}
          </select>
          <span className="mt-1 block text-xs text-slate-500">{roleHelp[role]}</span>
        </label>
      </div>
      {role === "ward_officer" && (
        <div className="mt-3 border-t border-slate-100 pt-3">
          <p className="text-sm font-semibold text-slate-900">Wards ({covered.length})</p>
          {covered.length === 0 && <p className="text-sm text-amber-800">No wards: this officer will see no tickets.</p>}
          <ul className="mt-2 flex flex-wrap gap-2">
            {covered.map((w) => (
              <li key={`${w.corporation}-${w.number}`} className="inline-flex items-center gap-1 rounded-full bg-navy-50 px-3 py-1 text-sm text-navy-900 ring-1 ring-navy-100">
                {shortWard(w)}
                <button type="button" aria-label={`Remove ${shortWard(w)}`} onClick={() => setCovered((c) => c.filter((x) => !sameWard(x, w)))}
                  className="ml-1 font-bold text-navy-700 hover:text-rose-700">×</button>
              </li>
            ))}
          </ul>
          <div className="mt-3">
            <WardPicker wards={wards} label="Add ward" idPrefix={`add-${member.id}`}
              onPick={(w) => setCovered((c) => (c.some((x) => sameWard(x, w)) ? c : [...c, w]))} />
          </div>
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button type="button" disabled={!dirty || busy} onClick={() => void save()}
          className="rounded-md bg-navy-800 px-4 py-1.5 text-sm font-semibold text-white hover:bg-navy-900 disabled:bg-slate-400">
          {busy ? "Saving…" : "Save"}
        </button>
        {dirty && !busy && (
          <button type="button" onClick={() => { setRole(member.role); setCovered(member.wards); setMessage(null); }}
            className="text-sm font-semibold text-navy-700 underline underline-offset-4">Undo changes</button>
        )}
        {message && <p role="status" className={`text-sm ${message.ok ? "text-emerald-800" : "text-rose-800"}`}>{message.text}</p>}
      </div>
    </li>
  );
}
