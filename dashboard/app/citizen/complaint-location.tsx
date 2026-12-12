"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import type { TicketLocation } from "../ticket-map";
import { wardStatusLabel } from "../ward-label";

const TicketMap = dynamic(() => import("../ticket-map"), {
  ssr: false,
  loading: () => <p role="status" className="text-sm text-slate-600">Loading map…</p>,
});

export default function ComplaintLocation({
  apiUrl,
  ticketId,
  token,
}: {
  apiUrl: string;
  ticketId: string;
  token: string; // the citizen's verification token: they may see only their own ticket
}) {
  const [ticket, setTicket] = useState<TicketLocation | null>(null);
  const [waiting, setWaiting] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const deadline = Date.now() + 30_000;
    let retry: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const response = await fetch(`${apiUrl}/citizen/tickets/${encodeURIComponent(ticketId)}`, {
          cache: "no-store",
          headers: { Authorization: `Bearer ${token}` },
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]),
        });
        if (response.ok) {
          const result = (await response.json()) as TicketLocation;
          if (controller.signal.aborted) return;
          if (result?.lat != null && result.lng != null) {
            setTicket(result);
            return;
          }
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
  }, [apiUrl, ticketId, token]);

  return (
    <section className="mt-6 border-t border-slate-200 pt-5" aria-label="Reported location">
      <h3 className="mb-2 font-semibold text-slate-900">Reported location</h3>
      {ticket ? (
        <>
          <p className="mb-2 text-sm font-medium text-slate-800">{wardStatusLabel(ticket.ward, ticket.suggested_wards)}</p>
          <p className="mb-3 text-sm text-slate-600">
            {ticket.location_source === "geocoded"
              ? `Approximate area${ticket.location_accuracy_m != null ? ` (about ${Math.round(ticket.location_accuracy_m / 100) * 100} m radius)` : ""}`
              : ticket.location_source === "map_pin"
                ? "Citizen selected map pin"
                : ticket.location_source === "gps"
                  ? `Device GPS${ticket.location_accuracy_m != null ? ` (±${Math.round(ticket.location_accuracy_m)} m)` : ""}`
                  : "Location source unavailable"}
            {ticket.place_text && ` · ${ticket.place_text}`}
          </p>
          <TicketMap tickets={[ticket]} compact />
        </>
      ) : (
        <p role="status" className="text-sm text-slate-600">
          {waiting ? "Checking for a map location…" : "A map location is not available yet. Your ticket is registered."}
        </p>
      )}
    </section>
  );
}
