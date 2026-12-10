"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import type { TicketLocation } from "../ticket-map";
import { wardStatusLabel } from "../ward-label";

const TicketMap = dynamic(() => import("../ticket-map"), {
  ssr: false,
  loading: () => <p role="status">Loading map…</p>,
});

export default function ComplaintLocation({
  apiUrl,
  ticketId,
}: {
  apiUrl: string;
  ticketId: string;
}) {
  const [ticket, setTicket] = useState<TicketLocation | null>(null);
  const [waiting, setWaiting] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const deadline = Date.now() + 30_000;
    let retry: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const response = await fetch(`${apiUrl}/tickets?ticket_id=${encodeURIComponent(ticketId)}`, {
          cache: "no-store",
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]),
        });
        if (response.ok) {
          const [result] = (await response.json()) as TicketLocation[];
          if (controller.signal.aborted) return;
          if (result) setTicket(result);
          if (result?.lat != null && result.lng != null) return;
        }
      } catch {
        // Retry a short-lived API failure while the confirmation is still open.
      }
      if (controller.signal.aborted) return;
      if (Date.now() < deadline) retry = setTimeout(() => void load(), 1500);
      else setWaiting(false);
    };
    void load();
    return () => {
      controller.abort();
      clearTimeout(retry);
    };
  }, [apiUrl, ticketId]);

  return (
    <section className="mt-6 border-t border-slate-200 pt-4" aria-label="Reported location">
      <h2 className="mb-2 font-semibold text-slate-800">Reported location</h2>
      {ticket && (
        <p className="mb-3 text-sm font-medium text-slate-800">
          {wardStatusLabel(ticket.ward, ticket.suggested_wards)}
        </p>
      )}
      {ticket?.lat != null && ticket.lng != null ? (
        <>
          <p className="mb-3 text-sm text-slate-600">
            {ticket.location_source === "geocoded" ? "Approximate area" : ticket.location_source === "map_pin" ? "Map pin" : "Attached device location"}
            {ticket.place_text && ` · ${ticket.place_text}`}
          </p>
          <TicketMap tickets={[ticket]} compact />
        </>
      ) : (
        <p role="status" className="text-sm text-slate-600">
          {waiting ? "Checking for a map location…" : "No map pin is available for this report."}
        </p>
      )}
    </section>
  );
}
