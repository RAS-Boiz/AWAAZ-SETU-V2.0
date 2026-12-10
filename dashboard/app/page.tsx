"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import type { TicketLocation } from "./ticket-map";
import { categoryColors, categoryLabels, statusStyle } from "./categories";
import { wardStatusLabel } from "./ward-label";

const TicketMap = dynamic(() => import("./ticket-map"), {
  ssr: false,
  loading: () => <p role="status" className="py-10 text-center text-slate-600">Loading map…</p>,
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
        .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    load();
    const t = setInterval(load, POLL_MS);
    return () => { controller.abort(); clearInterval(t); };
  }, [areaFilter, wardNumber]);

  const newCount = tickets.filter((t) => t.status === "new").length;
  const reportCount = tickets.reduce((sum, t) => sum + t.reporter_count, 0);
  const mappedCount = tickets.filter((t) => t.lat != null && t.lng != null).length;
  const stats = [
    { label: "Total tickets", value: tickets.length, accent: "border-t-navy-700" },
    { label: "New, awaiting action", value: newCount, accent: "border-t-saffron" },
    { label: "Citizen reports received", value: reportCount, accent: "border-t-tricolour-green" },
    { label: "Tickets with a map location", value: mappedCount, accent: "border-t-sky-600" },
  ];

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-slate-300 pb-5">
        <div>
          <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">Officer workspace</p>
          <h1 className="mt-1 text-3xl font-bold tracking-tight text-navy-950">Grievance tickets</h1>
          <p className="mt-2 text-slate-600">Complaints filed by citizens through phone calls and the voice reporting page.</p>
        </div>
        <p className="flex items-center gap-2 text-sm text-slate-600" role="status">
          <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${error ? "bg-rose-600" : "animate-pulse bg-tricolour-green"}`} />
          {error ? "Not updating" : `Live · refreshes every ${POLL_MS / 1000} seconds`}
        </p>
      </div>

      {error && (
        <div role="alert" className="mb-6 border-l-4 border-rose-700 bg-rose-50 px-4 py-3 text-rose-900">
          <p className="font-semibold">The ticket service cannot be reached.</p>
          <p className="text-sm">Showing the last tickets loaded. Details: {error}</p>
        </div>
      )}

      <dl className="mb-8 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.map((stat) => (
          <div key={stat.label} className={`rounded-md border border-slate-200 border-t-4 ${stat.accent} bg-white px-4 py-3 shadow-sm`}>
            <dt className="text-sm text-slate-600">{stat.label}</dt>
            <dd className="mt-1 text-3xl font-bold tabular-nums text-navy-950">{stat.value}</dd>
          </div>
        ))}
      </dl>

      <div className="mb-4 flex flex-wrap gap-3 text-sm">
        <label className="flex items-center gap-2">
          Jurisdiction
          <select value={areaFilter} onChange={(event) => { setAreaFilter(event.target.value); setWardNumber(""); }} className="rounded-md border border-slate-300 px-2 py-1">
            <option value="">All complaints</option>
            <option value="verification">Ward verification needed</option>
            {["Central", "East", "North", "South", "West"].map((corporation) => <option key={corporation} value={corporation}>Bengaluru {corporation}</option>)}
          </select>
        </label>
        {areaFilter && areaFilter !== "verification" && <label className="flex items-center gap-2">Ward number
          <input type="number" min="1" step="1" value={wardNumber} onChange={(event) => setWardNumber(event.target.value)} className="w-24 rounded-md border border-slate-300 px-2 py-1" />
        </label>}
      </div>

      <section className="rounded-md border border-slate-200 bg-white shadow-sm" aria-labelledby="tickets-heading">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
          <h2 id="tickets-heading" className="text-lg font-semibold text-navy-950">All tickets</h2>
          <div className="inline-flex rounded-md border border-navy-700 p-0.5" role="group" aria-label="Ticket view">
            {(["table", "map"] as const).map((option) => (
              <button key={option} type="button" aria-pressed={view === option}
                onClick={() => setView(option)}
                className={`rounded px-4 py-1.5 text-sm font-semibold ${view === option ? "bg-navy-800 text-white" : "text-navy-800 hover:bg-navy-50"}`}>
                {option === "table" ? "Table view" : "Map view"}
              </button>
            ))}
          </div>
        </div>
        {view === "map" ? <div className="p-4"><TicketMap tickets={tickets} wardsUrl={`${API_URL}/wards`} /></div> : <div className="overflow-x-auto"><table className="w-full border-collapse text-left text-sm">
          <thead className="border-b-2 border-navy-800 bg-navy-50 text-navy-950">
            <tr>
              <th scope="col" className="px-4 py-3 font-semibold">Ticket no.</th>
              <th scope="col" className="px-4 py-3 font-semibold">Category</th>
              <th scope="col" className="px-4 py-3 font-semibold">Status</th>
              <th scope="col" className="px-4 py-3 font-semibold">Location</th>
              <th scope="col" className="px-4 py-3 text-right font-semibold">Reports</th>
              <th scope="col" className="px-4 py-3 font-semibold">Filed on</th>
            </tr>
          </thead>
          <tbody>
            {tickets.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-12 text-center text-slate-500">
                  <p className="font-medium text-slate-700">No tickets yet.</p>
                  <p className="mt-1">Make a call, file one from the citizen page, or run the fake Exotel client.</p>
                </td>
              </tr>
            )}
            {tickets.map((t) => {
              const status = statusStyle(t.status);
              return (
                <tr key={t.id} className="border-b border-slate-200 last:border-b-0 even:bg-slate-50 hover:bg-navy-50/60">
                  <td className="whitespace-nowrap px-4 py-3 font-mono font-semibold text-navy-900">{t.number}</td>
                  <td className="px-4 py-3">
                    <span className="flex items-center gap-2">
                      <span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: categoryColors[t.category] ?? categoryColors.other }} />
                      {categoryLabels[t.category] ?? t.category}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${status.className}`}>{status.label}</span>
                  </td>
                  <td className="px-4 py-3">
                    {t.place_text || (t.lat != null && t.lng != null ? "Device location" : <span className="text-slate-500">Not located</span>)}
                    {t.location_source === "geocoded" && <span className="block text-xs text-slate-500">Approximate area</span>}
                    <span className="block text-xs text-slate-500">{wardStatusLabel(t.ward, t.suggested_wards)}</span>
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">{t.reporter_count}</td>
                  <td className="whitespace-nowrap px-4 py-3 text-slate-700">{new Date(t.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</td>
                </tr>
              );
            })}
          </tbody>
        </table></div>}
      </section>
    </main>
  );
}
