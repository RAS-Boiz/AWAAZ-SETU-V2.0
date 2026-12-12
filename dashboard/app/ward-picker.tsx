"use client";

import { useEffect, useMemo, useState } from "react";
import { api, SignedOut } from "./officer";
import type { WardIdentity } from "./ward-label";

export const CORPORATIONS = ["Central", "East", "North", "South", "West"] as const;
export type WardRef = { corporation: string; number: number };

let catalog: Promise<WardIdentity[]> | null = null;

/** Every ward's name (no boundaries), fetched once per page load. */
export function useWardList(onSignedOut: () => void) {
  const [wards, setWards] = useState<WardIdentity[]>([]);
  useEffect(() => {
    catalog ??= api<WardIdentity[]>("/wards/list");
    catalog.then(setWards).catch((e: unknown) => {
      catalog = null;
      if (e instanceof SignedOut) onSignedOut();
    });
  }, [onSignedOut]);
  return wards;
}

export function shortWard(ward: WardIdentity) {
  return `${ward.corporation} ${ward.number} · ${ward.name}`;
}

/** Corporation, then a ward of it by name and number; calls onPick with the choice. */
export function WardPicker({
  wards,
  onPick,
  busy = false,
  label = "Assign",
  idPrefix,
}: {
  wards: WardIdentity[];
  onPick: (ward: WardIdentity) => void;
  busy?: boolean;
  label?: string;
  idPrefix: string;
}) {
  const [corporation, setCorporation] = useState<string>("East");
  const [number, setNumber] = useState("");
  const options = useMemo(() => wards.filter((w) => w.corporation === corporation), [wards, corporation]);
  const chosen = options.find((w) => String(w.number) === number);

  if (!wards.length) return <p className="text-sm text-slate-500">The ward list is not available (no ward boundaries installed).</p>;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <label htmlFor={`${idPrefix}-corp`} className="sr-only">Corporation</label>
      <select id={`${idPrefix}-corp`} value={corporation} onChange={(e) => { setCorporation(e.target.value); setNumber(""); }}
        className="rounded-md border border-slate-300 px-2 py-1.5">
        {CORPORATIONS.map((c) => <option key={c} value={c}>Bengaluru {c}</option>)}
      </select>
      <label htmlFor={`${idPrefix}-ward`} className="sr-only">Ward</label>
      <select id={`${idPrefix}-ward`} value={number} onChange={(e) => setNumber(e.target.value)}
        className="min-w-56 rounded-md border border-slate-300 px-2 py-1.5">
        <option value="">Choose a ward…</option>
        {options.map((w) => <option key={w.number} value={w.number}>{w.number} · {w.name}</option>)}
      </select>
      <button type="button" disabled={busy || !chosen} onClick={() => chosen && onPick(chosen)}
        className="rounded-md bg-navy-800 px-3 py-1.5 font-semibold text-white hover:bg-navy-900 disabled:bg-slate-400">
        {label}
      </button>
    </div>
  );
}
