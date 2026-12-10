"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import type { TicketLocation } from "./ticket-map";
import { wardStatusLabel } from "./ward-label";

const TicketMap = dynamic(() => import("./ticket-map"), {
  ssr: false,
  loading: () => <p role="status">Loading map…</p>,
});

// Week 1: hand-written type. Later: generated from contracts/openapi.json by openapi-typescript.
type Ticket = TicketLocation & {
  reporter_count: number;
  created_at: string;
};

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const POLL_MS = 3000; // week 5: replace polling with the /realtime WebSocket

export default function Home() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<"table" | "map">("table");
  const [areaFilter, setAreaFilter] = useState("");
  const [wardNumber, setWardNumber] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const filters = new URLSearchParams();
    if (areaFilter === "verification") filters.set("ward_status", "verification_needed");
    else if (areaFilter) {
      filters.set("corporation", areaFilter);
      if (Number(wardNumber) > 0) filters.set("ward_number", wardNumber);
    }
    const load = () =>
      fetch(`${API_URL}/tickets?${filters}`, { signal: controller.signal })
        .then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          return r.json() as Promise<Ticket[]>;
        })
        .then((data) => {
          setTickets((previous) =>
            JSON.stringify(previous) === JSON.stringify(data) ? previous : data,
          );
          setError(null);
        })
        .catch((e: unknown) => {
          if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e));
        });
    load();
    const t = setInterval(load, POLL_MS);
    return () => { controller.abort(); clearInterval(t); };
  }, [areaFilter, wardNumber]);

  return (
    <main className="mx-auto max-w-5xl p-8">
      <h1 className="mb-1 text-2xl font-semibold">Awaaz Setu — tickets</h1>
      <p className="mb-6 text-sm text-slate-500">
        Refreshes every {POLL_MS / 1000} s
        <a href="/citizen" className="ml-4 font-medium text-teal-800 underline">Open citizen voice demo</a>
        {error && <span className="ml-2 text-red-600">· API unreachable ({error})</span>}
      </p>
      <div className="mb-4 flex gap-2" role="group" aria-label="Ticket view">
        {(["table", "map"] as const).map((option) => (
          <button key={option} type="button" aria-pressed={view === option}
            onClick={() => setView(option)}
            className={`rounded-lg border px-4 py-2 text-sm font-medium capitalize ${view === option ? "border-teal-800 bg-teal-800 text-white" : "border-slate-300 text-slate-700"}`}>
            {option}
          </button>
        ))}
      </div>
      <div className="mb-4 flex flex-wrap gap-3 text-sm">
        <label className="flex items-center gap-2">
          Jurisdiction
          <select value={areaFilter} onChange={(event) => { setAreaFilter(event.target.value); setWardNumber(""); }}
            className="rounded-md border border-slate-300 px-2 py-1">
            <option value="">All complaints</option>
            <option value="verification">Ward verification needed</option>
            {["Central", "East", "North", "South", "West"].map((corporation) => (
              <option key={corporation} value={corporation}>Bengaluru {corporation}</option>
            ))}
          </select>
        </label>
        {areaFilter && areaFilter !== "verification" && (
          <label className="flex items-center gap-2">
            Ward number
            <input type="number" min="1" step="1" value={wardNumber}
              onChange={(event) => setWardNumber(event.target.value)}
              className="w-24 rounded-md border border-slate-300 px-2 py-1" />
          </label>
        )}
      </div>
      {view === "map" ? <TicketMap tickets={tickets} wardsUrl={`${API_URL}/wards`} /> : <div className="overflow-x-auto"><table className="w-full border-collapse bg-white text-left text-sm shadow-sm">
        <thead className="bg-slate-800 text-slate-50">
          <tr>
            <th className="px-3 py-2">Ticket</th>
            <th className="px-3 py-2">Category</th>
            <th className="px-3 py-2">Status</th>
            <th className="px-3 py-2">Location</th>
            <th className="px-3 py-2">Reporters</th>
            <th className="px-3 py-2">Created</th>
          </tr>
        </thead>
        <tbody>
          {tickets.length === 0 && (
            <tr>
              <td colSpan={6} className="px-3 py-6 text-center text-slate-500">
                No tickets yet. Make a call (or run the fake Exotel client).
              </td>
            </tr>
          )}
          {tickets.map((t) => (
            <tr key={t.id} className="border-b border-slate-200">
              <td className="px-3 py-2 font-mono font-medium">{t.number}</td>
              <td className="px-3 py-2 capitalize">{t.category}</td>
              <td className="px-3 py-2">{t.status}</td>
              <td className="px-3 py-2">
                {t.place_text || (t.location_source === "map_pin" ? "Map pin" : t.lat != null && t.lng != null ? "Device location" : "Unlocated")}
                {t.location_source === "geocoded" && <span className="block text-xs text-slate-500">Approximate area</span>}
                <span className="block text-xs text-slate-500">
                  {wardStatusLabel(t.ward, t.suggested_wards)}
                </span>
              </td>
              <td className="px-3 py-2">{t.reporter_count}</td>
              <td className="px-3 py-2">{new Date(t.created_at).toLocaleString("en-IN")}</td>
            </tr>
          ))}
        </tbody>
      </table></div>}
    </main>
  );
}
