"use client";

import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";

export type TicketLocation = {
  id: string;
  number: string;
  category: string;
  status: string;
  place_text?: string | null;
  lat?: number | null;
  lng?: number | null;
  location_source?: "gps" | "geocoded" | "none";
};

const categoryColors: Record<string, string> = {
  pothole: "#b45309",
  water: "#1d4ed8",
  garbage: "#15803d",
  streetlight: "#7e22ce",
  drain: "#0e7490",
  other: "#475569",
};

const tileUrl = process.env.NEXT_PUBLIC_MAP_TILE_URL
  || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const tileAttribution = process.env.NEXT_PUBLIC_MAP_TILE_ATTRIBUTION
  || '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const bengaluru: L.LatLngTuple = [12.9716, 77.5946];

export default function TicketMap({
  tickets,
  compact = false,
}: {
  tickets: TicketLocation[];
  compact?: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const markers = useRef<L.LayerGroup | null>(null);
  const previousPoints = useRef<string | null>(null);
  const located = tickets.filter((ticket) => ticket.lat != null && ticket.lng != null).length;

  useEffect(() => {
    if (!container.current) return;
    const instance = L.map(container.current).setView(bengaluru, 12);
    L.tileLayer(tileUrl, { attribution: tileAttribution, maxZoom: 19 }).addTo(instance);
    map.current = instance;
    markers.current = L.layerGroup().addTo(instance);
    previousPoints.current = null;
    return () => {
      instance.remove();
      map.current = null;
      markers.current = null;
    };
  }, []);

  useEffect(() => {
    const instance = map.current;
    const layer = markers.current;
    if (!instance || !layer) return;
    layer.clearLayers();
    const locations = new Map<string, { point: L.LatLngTuple; reports: TicketLocation[] }>();
    for (const ticket of tickets) {
      const { lat, lng } = ticket;
      if (lat == null || lng == null) continue;
      const point: L.LatLngTuple = [lat, lng];
      const key = point.join(",");
      const location = locations.get(key);
      if (location) location.reports.push(ticket);
      else locations.set(key, { point, reports: [ticket] });
    }
    for (const { point, reports } of locations.values()) {
      const popup = document.createElement("div");
      popup.className = "max-h-60 space-y-2 overflow-y-auto";
      for (const ticket of reports) {
        const entry = document.createElement("div");
        const title = document.createElement("strong");
        title.textContent = ticket.number;
        const details = document.createElement("div");
        details.textContent = [
          ticket.category,
          ticket.status,
          ticket.place_text,
          ticket.location_source === "geocoded" ? "Approximate area" : null,
        ].filter(Boolean).join(" · ");
        entry.append(title, details);
        popup.append(entry);
      }
      const first = reports[0];
      const sameCategory = reports.every((ticket) => ticket.category === first.category);
      const color = sameCategory ? categoryColors[first.category] ?? categoryColors.other : categoryColors.other;
      const label = reports.length > 1 ? `${reports.length} tickets at this location` : `${first.number} ${first.category}`;
      const marker = L.marker(point, {
        title: label,
        alt: label,
        icon: L.divIcon({
          className: "rounded-full border-2 border-white shadow",
          iconSize: [18, 18],
          html: `<span style="display:block;width:100%;height:100%;border-radius:50%;background:${color}"></span>`,
        }),
      });
      marker.bindPopup(popup).addTo(layer);
    }
    const pointKey = [...locations.keys()].sort().join(";");
    if (previousPoints.current !== pointKey) {
      if (locations.size) {
        const points = [...locations.values()].map(({ point }) => point);
        instance.fitBounds(points, { padding: [32, 32], maxZoom: 15 });
      }
      else instance.setView(bengaluru, 12);
      previousPoints.current = pointKey;
    }
  }, [tickets]);

  return (
    <section aria-label="Ticket map">
      {!compact && <p className="mb-3 text-sm text-slate-600">
        {located} mapped · {tickets.length - located} without coordinates
      </p>}
      <div ref={container} className={`z-0 rounded-lg border border-slate-200 ${compact ? "h-72" : "h-[min(60vh,520px)] min-h-72"}`} />
      {!compact && <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-2 text-sm capitalize text-slate-600">
        {Object.entries(categoryColors).map(([category, color]) => (
          <li key={category} className="flex items-center gap-2">
            <span aria-hidden className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
            {category}
          </li>
        ))}
      </ul>}
    </section>
  );
}
