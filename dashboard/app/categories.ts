// Shared by the map, the officer table and the citizen page. Kept out of ticket-map.tsx
// so importing it does not pull Leaflet (which needs `window`) into server rendering.
export const categoryColors: Record<string, string> = {
  pothole: "#b45309",
  water: "#1d4ed8",
  garbage: "#15803d",
  streetlight: "#7e22ce",
  drain: "#0e7490",
  other: "#475569",
};

export const categoryLabels: Record<string, string> = {
  pothole: "Potholes & damaged roads",
  water: "Water supply",
  garbage: "Garbage collection",
  streetlight: "Streetlights",
  drain: "Drains & sewage",
  other: "Other civic issues",
};

export const statusStyles: Record<string, { label: string; className: string }> = {
  new: { label: "New", className: "bg-sky-50 text-sky-900 ring-sky-700/25" },
  acknowledged: { label: "Acknowledged", className: "bg-indigo-50 text-indigo-900 ring-indigo-700/25" },
  in_progress: { label: "In progress", className: "bg-amber-50 text-amber-900 ring-amber-700/25" },
  resolved: { label: "Resolved", className: "bg-emerald-50 text-emerald-900 ring-emerald-700/25" },
  closed: { label: "Closed", className: "bg-slate-100 text-slate-700 ring-slate-500/25" },
  reopened: { label: "Reopened", className: "bg-rose-50 text-rose-900 ring-rose-700/25" },
  rejected: { label: "Rejected", className: "bg-slate-100 text-slate-600 ring-slate-500/25" },
};

export function statusStyle(status: string) {
  return statusStyles[status] ?? {
    label: status.replace(/_/g, " "),
    className: "bg-slate-100 text-slate-700 ring-slate-500/25",
  };
}
