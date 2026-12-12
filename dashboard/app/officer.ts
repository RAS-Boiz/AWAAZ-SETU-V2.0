"use client";

// Officer pages share: the session check, API calls that notice an expired session, and the
// ticket types. Week 1 kept types hand-written; they mirror contracts/awaaz_contracts/models.py.
import { useCallback, useEffect, useState } from "react";
import type { Officer, Role } from "./officer-sign-in";
import type { TicketLocation } from "./ticket-map";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Priority = "critical" | "high" | "normal";

export type Ticket = TicketLocation & {
  reporter_count: number;
  created_at: string;
  priority: Priority;
  department: string | null;
  deadline_at: string | null;
  summary_en: string | null;
  needs_review: boolean;
  injury: boolean;
  emergency: boolean;
  landmark_name: string | null;
  ward_id: string | null;
  ward_source?: "auto" | "landmark" | "officer" | null;
};

export type Reporter = {
  complaint_id: string;
  created_at: string;
  lang: string;
  transcript: string;
  summary_en: string | null;
  landmark_text: string | null;
  caller: string; // masked by the API: "•••• 3210"
  injury: boolean;
  has_recording: boolean;
};

export type TicketDetail = Ticket & { reporters: Reporter[] };

export type Landmark = {
  id: number;
  name: string;
  kind: "landmark" | "area";
  ward_id: string;
  lat: number;
  lng: number;
};

export class SignedOut extends Error {
  constructor() {
    super("signed out");
  }
}

/** fetch() with the officer cookie. Throws SignedOut on 401, Error with the API's reason otherwise. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: init.body ? { "Content-Type": "application/json", ...init.headers } : init.headers,
  });
  if (response.status === 401) throw new SignedOut();
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: unknown };
    throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

/** undefined while checking the cookie, null when signed out. */
export function useOfficer() {
  const [officer, setOfficer] = useState<Officer | null | undefined>(undefined);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    fetch(`${API_URL}/auth/officer/me`, { credentials: "include" })
      .then((r) => (r.ok ? (r.json() as Promise<Officer>) : null))
      .then(setOfficer)
      .catch(() => {
        setOfficer(null);
        setNotice("The ticket service cannot be reached right now.");
      });
  }, []);

  const signOut = useCallback(async () => {
    await fetch(`${API_URL}/auth/officer/logout`, { method: "POST", credentials: "include" }).catch(() => undefined);
    setOfficer(null);
    setNotice("You have signed out.");
  }, []);

  const expired = useCallback(() => {
    setOfficer(null);
    setNotice("Your session has ended. Please sign in again.");
  }, []);

  const signedIn = useCallback((value: Officer) => {
    setNotice("");
    setOfficer(value);
  }, []);

  return { officer, notice, signOut, expired, signedIn };
}

export const roleLabels: Record<Role, string> = {
  admin: "Administrator",
  supervisor: "Supervisor · all wards",
  ward_officer: "Ward officer",
  callback_agent: "Callback agent",
};

/** Who works tickets (ward officers only in their own wards). */
export const worksTickets = (role: Role) => role !== "callback_agent";
/** Who moves tickets between wards. */
export const assignsWards = (role: Role) => role === "admin" || role === "supervisor";
/** Who calls back citizens the voice agent could not help. */
export const worksCallbacks = (role: Role) => role !== "ward_officer";

export const priorityStyles: Record<Priority, { label: string; className: string }> = {
  critical: { label: "Critical", className: "bg-rose-700 text-white ring-rose-800" },
  high: { label: "High", className: "bg-amber-100 text-amber-950 ring-amber-700/40" },
  normal: { label: "Normal", className: "bg-slate-100 text-slate-700 ring-slate-500/25" },
};

/** "Due in 2 days", "Due in 5 hours", "Overdue by 1 day" (null without a deadline). */
export function dueLabel(deadline: string | null, now = Date.now()): { text: string; overdue: boolean } | null {
  if (!deadline) return null;
  const ms = new Date(deadline).getTime() - now;
  const hours = Math.round(Math.abs(ms) / 3_600_000);
  const span = hours >= 48 ? `${Math.round(hours / 24)} days` : hours >= 24 ? "1 day" : `${Math.max(hours, 1)} hour${hours === 1 ? "" : "s"}`;
  return ms < 0 ? { text: `Overdue by ${span}`, overdue: true } : { text: `Due in ${span}`, overdue: false };
}

export function formatWhen(iso: string) {
  return new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}
