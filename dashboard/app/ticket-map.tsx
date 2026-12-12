"use client";

import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import { categoryLabels } from "./categories";
import { wardLabel, wardStatusLabel, type WardIdentity } from "./ward-label";

export type TicketLocation = {
  id: string;
  number: string;
  category: string;
  status: string;
  place_text?: string | null;
  lat?: number | null;
  lng?: number | null;
  location_source?: "gps" | "map_pin" | "geocoded" | "place_search" | "none";
  location_accuracy_m?: number | null;
  ward?: WardIdentity | null;
  suggested_wards?: WardIdentity[];
  priority?: "critical" | "high" | "normal";
  reporter_count?: number;
};

const priorityRank = { critical: 0, high: 1, normal: 2 } as const;
/** Sprint plan §10: pins are coloured by priority. */
export const priorityPinColors = { critical: "#dc2626", high: "#ea580c", normal: "#2563eb" } as const;

/** Pin diameter: 18 px for one report, growing with reports (capped so pins stay readable). */
export function pinSize(reports: number) {
  return Math.round(Math.min(44, 18 + 6 * Math.log2(Math.max(1, reports))));
}

const tileUrl = process.env.NEXT_PUBLIC_MAP_TILE_URL
  || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const tileAttribution = process.env.NEXT_PUBLIC_MAP_TILE_ATTRIBUTION
  || '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const bengaluru: L.LatLngTuple = [12.9716, 77.5946];

export default function TicketMap({
  tickets,
  compact = false,
  wardsUrl,
  onPick,
  selectedPoint,
  linkTickets = false,
}: {
  tickets: TicketLocation[];
  compact?: boolean;
  wardsUrl?: string;
  onPick?: (lat: number, lng: number) => void;
  selectedPoint?: { lat: number; lng: number } | null;
  linkTickets?: boolean; // officer map: each ticket in a popup links to its page
}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const markers = useRef<L.LayerGroup | null>(null);
  const previousPoints = useRef<string | null>(null);
  const pinMarker = useRef<L.CircleMarker | null>(null);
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
    if (!instance || !onPick) return;
    const choose = (event: L.LeafletMouseEvent) => onPick(event.latlng.lat, event.latlng.lng);
    instance.on("click", choose);
    return () => { instance.off("click", choose); };
  }, [onPick]);

  useEffect(() => {
    const instance = map.current;
    if (!instance || !wardsUrl) return;
    const controller = new AbortController();
    let boundaries: L.GeoJSON | undefined;
    void fetch(wardsUrl, { signal: controller.signal })
      .then((response) => response.ok ? response.json() : null)
      .then((geojson: Parameters<typeof L.geoJSON>[0]) => {
        if (controller.signal.aborted || !geojson) return;
        boundaries = L.geoJSON(geojson, {
          style: { color: "#0f766e", weight: 1, fillOpacity: 0.06 },
          onEachFeature: (feature, layer) => {
            if (feature.properties) layer.bindTooltip(wardLabel(feature.properties));
          },
        }).addTo(instance);
      })
      .catch(() => undefined);
    return () => { controller.abort(); boundaries?.remove(); };
  }, [wardsUrl]);

  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    pinMarker.current?.remove();
    pinMarker.current = selectedPoint
      ? L.circleMarker([selectedPoint.lat, selectedPoint.lng], {
          radius: 9, color: "#fff", weight: 3, fillColor: "#0f766e", fillOpacity: 1,
        }).addTo(instance)
      : null;
    if (selectedPoint) {
      instance.setView([selectedPoint.lat, selectedPoint.lng], Math.max(instance.getZoom(), 16));
    }
    return () => { pinMarker.current?.remove(); pinMarker.current = null; };
  }, [selectedPoint]);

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
        const title = document.createElement(linkTickets ? "a" : "strong");
        title.textContent = ticket.number;
        if (title instanceof HTMLAnchorElement) {
          title.href = `/tickets/${encodeURIComponent(ticket.id)}`;
          title.className = "font-semibold underline";
        }
        const details = document.createElement("div");
        details.textContent = [
          ticket.priority && ticket.priority !== "normal" ? ticket.priority.toUpperCase() : null,
          categoryLabels[ticket.category] ?? ticket.category,
          ticket.status,
          ticket.reporter_count && ticket.reporter_count > 1 ? `${ticket.reporter_count} reports` : null,
          ticket.place_text,
          ticket.location_source === "geocoded" ? "Approximate area" : null,
          ticket.location_source === "map_pin" ? "Citizen map pin" : null,
          ticket.location_source === "place_search" ? "Found on map from the caller's description" : null,
          ticket.location_source === "gps" && ticket.location_accuracy_m != null
            ? `GPS ±${Math.round(ticket.location_accuracy_m)} m`
            : null,
          wardStatusLabel(ticket.ward, ticket.suggested_wards),
        ].filter(Boolean).join(" · ");
        entry.append(title, details);
        popup.append(entry);
      }
      const first = reports[0];
      const reporters = reports.reduce((sum, ticket) => sum + (ticket.reporter_count ?? 1), 0);
      const urgent = reports.reduce<"critical" | "high" | "normal">(
        (best, ticket) => (priorityRank[ticket.priority ?? "normal"] < priorityRank[best] ? ticket.priority ?? "normal" : best),
        "normal",
      );
      const size = pinSize(reporters);
      const color = priorityPinColors[urgent];
      const label = (reports.length > 1 ? `${reports.length} tickets at this location` : `${first.number} ${first.category}`)
        + (reporters > 1 ? `, ${reporters} reports` : "") + (urgent !== "normal" ? `, ${urgent} priority` : "");
      const marker = L.marker(point, {
        title: label,
        alt: label,
        zIndexOffset: urgent === "critical" ? 1000 : urgent === "high" ? 500 : 0,
        icon: L.divIcon({
          className: "rounded-full shadow",
          iconSize: [size, size],
          html: `<span style="display:flex;align-items:center;justify-content:center;width:100%;height:100%;border-radius:50%;`
            + `background:${color};border:2px solid #fff;color:#fff;font:600 11px/1 system-ui">`
            + `${reporters}</span>`,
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
      else if (selectedPoint) {
        instance.setView(
          [selectedPoint.lat, selectedPoint.lng],
          Math.max(instance.getZoom(), 16),
        );
      } else instance.setView(bengaluru, 12);
      previousPoints.current = pointKey;
    }
  }, [tickets, linkTickets, selectedPoint]);

  return (
    <section aria-label="Ticket map">
      {!compact && <p className="mb-3 text-sm text-slate-600">
        {located} mapped · {tickets.length - located} without coordinates
      </p>}
      <div ref={container} className={`z-0 rounded-lg border border-slate-300 ${compact ? "h-72" : "h-[min(60vh,520px)] min-h-72"}`} />
      {!compact && <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm text-slate-700" aria-label="Map legend">
        {(["critical", "high", "normal"] as const).map((level) => (
          <li key={level} className="flex items-center gap-2">
            <span aria-hidden className="h-3 w-3 rounded-full" style={{ backgroundColor: priorityPinColors[level] }} />
            {level[0].toUpperCase() + level.slice(1)}
          </li>
        ))}
        <li className="text-slate-600">Number on the pin = people who reported it; bigger pin = more reports</li>
      </ul>}
    </section>
  );
}
