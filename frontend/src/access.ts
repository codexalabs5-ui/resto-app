import type { Tenant } from "@/src/api";

// What the plan/status tag on each card says.
export function accessLabel(t: Tenant): { text: string; tone: "ok" | "warn" | "bad" } {
  const a = t.access;
  if (t.suspended) return { text: "Suspended", tone: "bad" };
  if (!a) return { text: "Active", tone: "ok" };
  if (!a.live) return { text: a.blockers.includes("email_unverified") ? "Email not verified" : "Not live", tone: "bad" };
  if (a.plan === "trial") return { text: `Trial · ${a.days_left} days left`, tone: (a.days_left ?? 0) <= 7 ? "warn" : "ok" };
  if (a.plan === "paid") return { text: `Paid · ${a.days_left} days left`, tone: (a.days_left ?? 0) <= 7 ? "warn" : "ok" };
  return { text: a.days_left !== null ? `Free · ${a.days_left} days left` : "Free access", tone: "ok" };
}
