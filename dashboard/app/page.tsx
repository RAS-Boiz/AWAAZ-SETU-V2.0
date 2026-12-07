"use client";

import { useEffect, useState } from "react";

// Week 1: hand-written type. Later: generated from contracts/openapi.json by openapi-typescript.
type Ticket = {
  id: string;
  number: string;
  category: string;
  status: string;
  reporter_count: number;
  created_at: string;
};

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const POLL_MS = 3000; // week 5: replace polling with the /realtime WebSocket

export default function Home() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () =>
      fetch(`${API_URL}/tickets`)
        .then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          return r.json() as Promise<Ticket[]>;
        })
        .then((data) => {
          setTickets(data);
          setError(null);
        })
        .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
    load();
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, []);

  return (
    <main className="mx-auto max-w-5xl p-8">
      <h1 className="mb-1 text-2xl font-semibold">Awaaz Setu — tickets</h1>
      <p className="mb-6 text-sm text-slate-500">
        Refreshes every {POLL_MS / 1000} s
        <a href="/citizen" className="ml-4 font-medium text-teal-800 underline">Open citizen voice demo</a>
        {error && <span className="ml-2 text-red-600">· API unreachable ({error})</span>}
      </p>
      <table className="w-full border-collapse bg-white text-left text-sm shadow-sm">
        <thead className="bg-slate-800 text-slate-50">
          <tr>
            <th className="px-3 py-2">Ticket</th>
            <th className="px-3 py-2">Category</th>
            <th className="px-3 py-2">Status</th>
            <th className="px-3 py-2">Reporters</th>
            <th className="px-3 py-2">Created</th>
          </tr>
        </thead>
        <tbody>
          {tickets.length === 0 && (
            <tr>
              <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                No tickets yet. Make a call (or run the fake Exotel client).
              </td>
            </tr>
          )}
          {tickets.map((t) => (
            <tr key={t.id} className="border-b border-slate-200">
              <td className="px-3 py-2 font-mono font-medium">{t.number}</td>
              <td className="px-3 py-2 capitalize">{t.category}</td>
              <td className="px-3 py-2">{t.status}</td>
              <td className="px-3 py-2">{t.reporter_count}</td>
              <td className="px-3 py-2">{new Date(t.created_at).toLocaleString("en-IN")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
