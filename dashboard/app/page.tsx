"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { categoryColors, categoryLabels, statusStyle } from "./categories";
import { api, API_URL, formatWhen, roleLabels, SignedOut, useOfficer, worksTickets, type Ticket } from "./officer";
import OfficerSignIn from "./officer-sign-in";
import RoleNotice from "./role-notice";
import { shortWard } from "./ward-picker";
import { DueText, PriorityBadge } from "./ticket-badges";
import { wardStatusLabel } from "./ward-label";

const TicketMap = dynamic(() => import("./ticket-map"), {
  ssr: false,
  loading: () => <p role="status" className="py-10 text-center text-slate-600">Loading map…</p>,
});

const POLL_MS = 3000; // week 5: replace polling with the /realtime WebSocket
const sortOptions = {
  priority: "Most urgent first",
  reporters: "Most reported first",
  newest: "Newest first",
} as const;
type Sort = keyof typeof sortOptions;

/** The same filters drive the table, the map and the Excel download. */
function ticketFilters(sort: Sort, queue: "all" | "review", areaFilter: string, wardNumber: string) {
  const filters = new URLSearchParams({ sort });
  if (queue === "review") filters.set("needs_review", "true");
  if (areaFilter === "verification") filters.set("ward_status", "verification_needed");
  else if (areaFilter) {
    filters.set("corporation", areaFilter);
    if (Number(wardNumber) > 0) filters.set("ward_number", wardNumber);
  }
  return filters;
}

export default function Home() {
  const { officer, notice, signOut, expired, signedIn } = useOfficer();
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<"table" | "map">("table");
  const [queue, setQueue] = useState<"all" | "review">("all");
  const [sort, setSort] = useState<Sort>("priority");
  const [areaFilter, setAreaFilter] = useState("");
  const [wardNumber, setWardNumber] = useState("");
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  async function downloadExcel() {
    setExporting(true);
    setExportError(null);
    try {
      const response = await fetch(`${API_URL}/tickets/export?${ticketFilters(sort, queue, areaFilter, wardNumber)}`, { credentials: "include" });
      if (response.status === 401) { expired(); return; }
      if (!response.ok) throw new Error(`The server answered ${response.status}`);
      const disposition = response.headers.get("Content-Disposition") ?? "";
      const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? "awaaz-tickets.xlsx";
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (e: unknown) {
      setExportError(e instanceof Error ? e.message : String(e));
    } finally {
      setExporting(false);
    }
  }

  useEffect(() => {
    if (!officer || !worksTickets(officer.role)) return;
    const controller = new AbortController();
    const filters = ticketFilters(sort, queue, areaFilter, wardNumber);
    filters.set("limit", "200");
    const load = () =>
      api<Ticket[]>(`/tickets?${filters}`, { signal: controller.signal })
        .then((data) => {
          setTickets((previous) => (JSON.stringify(previous) === JSON.stringify(data) ? previous : data));
          setError(null);
        })
        .catch((e: unknown) => {
          if (controller.signal.aborted) return;
          if (e instanceof SignedOut) { setTickets([]); expired(); return; }
          setError(e instanceof Error ? e.message : String(e));
        });
    load();
    const t = setInterval(load, POLL_MS);
    return () => { controller.abort(); clearInterval(t); };
  }, [officer, queue, sort, areaFilter, wardNumber, expired]);

  if (officer === undefined) {
    return <main className="mx-auto max-w-6xl px-4 py-16 text-center text-slate-600 sm:px-6"><p role="status">Checking your sign-in…</p></main>;
  }
  if (officer === null) {
    return <OfficerSignIn apiUrl={API_URL} notice={notice} onSignedIn={(o) => { setError(null); signedIn(o); }} />;
  }
  if (!worksTickets(officer.role)) {
    return <RoleNotice officer={officer} what="Tickets are handled by ward officers" href="/callbacks" linkText="Go to the callbacks queue" onSignOut={() => void signOut()} />;
  }
  const wardOfficer = officer.role === "ward_officer";

  const urgentCount = tickets.filter((t) => t.priority !== "normal").length;
  const reviewCount = tickets.filter((t) => t.needs_review).length;
  const reportCount = tickets.reduce((sum, t) => sum + t.reporter_count, 0);
  const stats = [
    { label: queue === "review" ? "Tickets needing a place" : "Total tickets", value: tickets.length, accent: "border-t-navy-700" },
    { label: "Critical or high priority", value: urgentCount, accent: "border-t-rose-700" },
    { label: "Need a place on the map", value: reviewCount, accent: "border-t-saffron" },
    { label: "Citizen reports received", value: reportCount, accent: "border-t-tricolour-green" },
  ];

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="mb-6 flex flex-wrap items-center justify-end gap-x-4 gap-y-2 rounded-md border border-slate-200 bg-white px-4 py-2 text-sm shadow-sm">
        <p className="mr-auto text-slate-700">
          {wardOfficer
            ? officer.wards.length
              ? <>Your wards: <strong className="text-navy-950">{officer.wards.map(shortWard).join("; ")}</strong></>
              : <strong className="text-amber-800">No wards are assigned to you yet. Ask your administrator.</strong>
            : <strong className="text-navy-950">{roleLabels[officer.role]}</strong>}
        </p>
        <p className="text-slate-700">
          Signed in as <strong className="text-navy-950">{officer.name}</strong>{" "}
          <span className="text-slate-500">({officer.email})</span>
        </p>
        <button type="button" onClick={() => { setTickets([]); void signOut(); }} className="font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">
          Sign out
        </button>
      </div>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-slate-300 pb-5">
        <div>
          <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">Officer workspace</p>
          <h1 className="mt-1 text-3xl font-bold tracking-tight text-navy-950">Grievance tickets</h1>
          <p className="mt-2 text-slate-600">
            {wardOfficer ? "Complaints from your wards, filed through phone calls and the voice reporting page." : "Complaints filed by citizens through phone calls and the voice reporting page."}
          </p>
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

      <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-3 text-sm">
        <div className="inline-flex rounded-md border border-navy-700 p-0.5" role="group" aria-label="Which tickets">
          {([["all", "All tickets"], ["review", "Needs a place"]] as const).map(([value, label]) => (
            <button key={value} type="button" aria-pressed={queue === value} onClick={() => setQueue(value)}
              className={`rounded px-4 py-1.5 font-semibold ${queue === value ? "bg-navy-800 text-white" : "text-navy-800 hover:bg-navy-50"}`}>
              {label}
            </button>
          ))}
        </div>
        <label className="flex items-center gap-2">
          Sort
          <select value={sort} onChange={(event) => setSort(event.target.value as Sort)} className="rounded-md border border-slate-300 px-2 py-1">
            {Object.entries(sortOptions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2">
          Jurisdiction
          <select value={areaFilter} onChange={(event) => { setAreaFilter(event.target.value); setWardNumber(""); }} className="rounded-md border border-slate-300 px-2 py-1">
            <option value="">{wardOfficer ? "All my wards" : "All complaints"}</option>
            {!wardOfficer && <option value="verification">Ward not yet assigned</option>}
            {["Central", "East", "North", "South", "West"].map((corporation) => <option key={corporation} value={corporation}>Bengaluru {corporation}</option>)}
          </select>
        </label>
        {areaFilter && areaFilter !== "verification" && <label className="flex items-center gap-2">Ward number
          <input type="number" min="1" step="1" value={wardNumber} onChange={(event) => setWardNumber(event.target.value)} className="w-24 rounded-md border border-slate-300 px-2 py-1" />
        </label>}
      </div>

      {queue === "review" && (
        <p className="mb-4 border-l-4 border-saffron bg-amber-50 px-4 py-3 text-sm text-amber-950">
          These callers named a place the system could not pin down (or only an area). Open a ticket, listen to the call,
          and choose the landmark or drop a pin. The caller&apos;s words are remembered for next time.
        </p>
      )}

      <section className="rounded-md border border-slate-200 bg-white shadow-sm" aria-labelledby="tickets-heading">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
          <h2 id="tickets-heading" className="text-lg font-semibold text-navy-950">{queue === "review" ? "Tickets needing a place" : "All tickets"}</h2>
          <div className="flex flex-wrap items-center gap-3">
          <button type="button" onClick={() => void downloadExcel()} disabled={exporting}
            title="Download the tickets matching these filters, with every citizen report, as an Excel file"
            className="rounded-md border border-tricolour-green px-3 py-1.5 text-sm font-semibold text-tricolour-green hover:bg-green-50 disabled:cursor-wait disabled:opacity-60">
            {exporting ? "Preparing…" : "Download Excel"}
          </button>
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
        </div>
        {exportError && <p role="alert" className="border-b border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-900">The Excel file could not be prepared. {exportError}</p>}
        {view === "map" ? <div className="p-4"><TicketMap tickets={tickets} wardsUrl={`${API_URL}/wards`} linkTickets /></div> : <div className="overflow-x-auto"><table className="w-full border-collapse text-left text-sm">
          <thead className="border-b-2 border-navy-800 bg-navy-50 text-navy-950">
            <tr>
              <th scope="col" className="px-4 py-3 font-semibold">Ticket no.</th>
              <th scope="col" className="px-4 py-3 font-semibold">Priority</th>
              <th scope="col" className="px-4 py-3 font-semibold">Problem</th>
              <th scope="col" className="px-4 py-3 font-semibold">Location</th>
              <th scope="col" className="px-4 py-3 text-right font-semibold">Reports</th>
              <th scope="col" className="px-4 py-3 font-semibold">Status</th>
              <th scope="col" className="px-4 py-3 font-semibold">Filed · due</th>
            </tr>
          </thead>
          <tbody>
            {tickets.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-12 text-center text-slate-500">
                  <p className="font-medium text-slate-700">{queue === "review" ? "Every ticket has a place. Nothing to review." : "No tickets yet."}</p>
                  {queue === "all" && <p className="mt-1">Call the helpline or file one from the citizen page.</p>}
                </td>
              </tr>
            )}
            {tickets.map((t) => {
              const status = statusStyle(t.status);
              return (
                <tr key={t.id} className={`border-b border-slate-200 last:border-b-0 hover:bg-navy-50/60 ${t.priority === "critical" ? "bg-rose-50/60" : "even:bg-slate-50"}`}>
                  <td className="whitespace-nowrap px-4 py-3 font-mono font-semibold">
                    <Link href={`/tickets/${t.id}`} className="text-navy-800 underline underline-offset-4 hover:text-navy-950">{t.number}</Link>
                  </td>
                  <td className="px-4 py-3"><PriorityBadge ticket={t} /></td>
                  <td className="px-4 py-3">
                    <span className="flex items-center gap-2">
                      <span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: categoryColors[t.category] ?? categoryColors.other }} />
                      {categoryLabels[t.category] ?? t.category}
                    </span>
                    {t.department && <span className="block text-xs text-slate-500">{t.department}</span>}
                  </td>
                  <td className="px-4 py-3">
                    {t.landmark_name || t.place_text || (t.lat != null && t.lng != null ? "Device location" : <span className="text-slate-500">Not located</span>)}
                    {t.needs_review && <span className="block text-xs font-semibold text-amber-800">Needs a place</span>}
                    {t.location_source === "geocoded" && !t.landmark_name && <span className="block text-xs text-slate-500">Approximate area</span>}
                    {t.location_source === "place_search" && <span className="block text-xs text-slate-500">Found on map from the caller&apos;s description</span>}
                    <span className="block text-xs text-slate-500">{wardStatusLabel(t.ward, t.suggested_wards)}</span>
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">{t.reporter_count}</td>
                  <td className="px-4 py-3">
                    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${status.className}`}>{status.label}</span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                    {formatWhen(t.created_at)}
                    <span className="block text-xs"><DueText deadline={t.deadline_at} /></span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table></div>}
      </section>
    </main>
  );
}
