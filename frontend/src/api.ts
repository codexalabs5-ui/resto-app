import type { ResolvedTheme } from "@/src/theme";
import * as FileSystem from "expo-file-system/legacy";
import * as Sharing from "expo-sharing";
import { Platform } from "react-native";

import { LocalFile, uploadForm } from "@/src/utils/upload";

import { storage } from "@/src/utils/storage";

// Native: JWT in the OS keychain, sent as a bearer header.
// Web: JWT lives only in an HttpOnly cookie set by the server; scripts never see it.
export const usesCookieSession = Platform.OS === "web";

// One key, one namespace (secure*) for both write (auth) and read (api). Native only.
export const TOKEN_KEY = "auth_token";
export const BASE = `${process.env.EXPO_PUBLIC_BACKEND_URL}/api`;

// Web only: CSRF secret from /auth/login or /me, kept in memory (never persisted).
let csrfToken: string | null = null;
export function setCsrfToken(token: string | null) {
  csrfToken = token;
}

export type Role = "owner" | "admin" | "billing" | "counter_staff" | "platform_super_admin";

// S1: the restaurant's plan and whether customers can order by QR right now.
export type Access = {
  plan: "trial" | "paid" | "comp";
  trial_ends_at: string | null;
  paid_until: string | null;
  comp_until: string | null;
  days_left: number | null;
  email_verified: boolean;
  live: boolean;
  blockers: ("suspended" | "email_unverified" | "trial_ended" | "subscription_ended" | "free_access_ended")[];
};

// S3a: fixed monthly price plans and each restaurant's charges (set by the platform admin).
export type Limits = { tables: number | null; staff: number | null; counters: number | null };
export type Plan = {
  id: string; name: string; description: string; monthly_paise: number; yearly_paise: number | null;
  limits: Limits; active: boolean; restaurants: number; created_at: string;
};
export type Discount = { kind: "percent" | "amount"; value: number; until: string | null; label: string };
export type Charge = { id: string; name: string; amount_paise: number; kind: "monthly" | "one_time"; added_at: string };
export type Charges = {
  plan: Plan | null; price_override_paise: number | null; discount: Discount | null; discount_active: boolean;
  extra_charges: Charge[]; lines: { label: string; amount_paise: number }[]; monthly_total_paise: number;
  one_time_total_paise: number; free: boolean; note: string | null;
};
export type TenantRow = Tenant & {
  city: string | null; plan_name: string | null; monthly_total_paise: number; owner_name: string | null; owner_email: string | null;
};
export type TenantDetail = {
  tenant: Tenant; city: string | null; source: string | null;
  users: { id: string; name: string; email: string; phone: string | null; role: Role; disabled: boolean; invite_pending: boolean }[];
  counts: { tables: number; staff: number; counters: number; menu_items: number; orders_30d: number };
  charges: Charges;
  history: { event: string; at: string; by: string | null; meta: Record<string, unknown> }[];
};
export type Subscription = { access: Access; charges: Charges; usage: { tables: number; staff: number; counters: number } };

export type Me = {
  id: string;
  tenant_id: string | null;
  tenant_slug: string | null;
  tenant_name: string | null;
  tenant_primary_color: string | null;
  tenant_logo_url: string | null;
  email: string;
  role: Role;
  name: string;
  counter_ids: string[];
  tenant_theme_preset?: string | null;
  tenant_font?: string | null;
  tenant_theme?: ResolvedTheme | null;
  csrf_token?: string | null;
  tenant_access?: Access | null;
  phone?: string | null;
  must_change_password?: boolean;
};

// S2: a one-time link to share: "invite" sets a first password, "reset" a new one.
export type AccessLink = { url: string; purpose: "invite" | "reset"; expires_at: string; emailed: boolean };

export type Tenant = {
  id: string;
  slug: string;
  name: string;
  payment_mode: "UPI_ONLY" | "PAY_LATER_ONLY" | "BOTH";
  logo_url: string | null;
  theme_preset: string;
  primary_color: string;
  suspended: boolean;
  created_at: string;
  access?: Access | null;
};

export type User = {
  id: string;
  tenant_id: string | null;
  email: string;
  role: Role;
  name: string;
  phone: string | null;
  counter_ids: string[];
  disabled: boolean;
  invite_pending: boolean;
  created_at: string;
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn;
}

async function authHeaders(method: string): Promise<Record<string, string>> {
  if (usesCookieSession) return csrfToken && method !== "GET" ? { "X-CSRF-Token": csrfToken } : {};
  const token = await storage.secureGet<string | null>(TOKEN_KEY, null);
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function readError(res: Response): Promise<ApiError> {
  const data = await res.json().catch(() => null);
  const detail = data?.detail;
  return new ApiError(res.status, typeof detail === "string" ? detail : (detail?.message ?? "Request failed"));
}

// Image upload (logo / menu photo) through the shared multipart helper.
export async function apiUpload(file: LocalFile): Promise<{ key: string; url: string }> {
  const res = await uploadForm(`${BASE}/uploads/images`, { files: { file }, headers: await authHeaders("POST") });
  if (!res.ok) throw await readError(res);
  return res.json();
}

// Authenticated file download: browser download on web, share sheet on phones.
export async function downloadFile(path: string, filename: string): Promise<void> {
  if (usesCookieSession) {
    const res = await fetch(`${BASE}${path}`, { credentials: "include" });
    if (!res.ok) throw await readError(res);
    const url = URL.createObjectURL(await res.blob());
    const a = globalThis.document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
    return;
  }
  const target = `${FileSystem.cacheDirectory}${filename}`;
  const res = await FileSystem.downloadAsync(`${BASE}${path}`, target, { headers: await authHeaders("GET") });
  if (res.status !== 200) throw new ApiError(res.status, "Download failed");
  await Sharing.shareAsync(res.uri);
}

export const fileUrl = (path?: string | null) => (path ? `${process.env.EXPO_PUBLIC_BACKEND_URL}${path}` : null);

// Money is integer paise end to end; these never use floating point.
export function formatPaise(paise: number): string {
  if (paise < 0) return `-${formatPaise(-paise)}`; // discounts, round-off
  const p = paise % 100;
  const rupees = (paise - p) / 100;
  return `₹${rupees.toLocaleString("en-IN")}.${String(p).padStart(2, "0")}`;
}

export function parseRupees(text: string): number | null {
  const m = /^\s*(\d{1,6})(?:\.(\d{1,2}))?\s*$/.exec(text);
  return m ? Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0")) : null;
}

export function paiseToInput(paise: number): string {
  return formatPaise(paise).slice(1).replace(/,/g, "");
}

export type Counter = { id: string; name: string; active: boolean };
export type Category = { id: string; name: string; sort_order: number };
export type MenuItem = {
  id: string;
  name: string;
  description: string;
  category_id: string;
  counter_id: string;
  price_paise: number;
  tax_rate: 5 | 18;
  tax_paise: number;
  price_with_tax_paise: number;
  is_veg: boolean;
  available: boolean;
  image_key: string | null;
  image_url: string | null;
};
export type TableRow = { id: string; number: number; name: string | null; active: boolean; qr_url: string; token_rotated_at: string | null };
export type Branding = {
  name: string;
  slug: string;
  theme_preset: string;
  primary_color: string;
  font: string;
  logo_key: string | null;
  logo_url: string | null;
  presets: Record<string, string>;
  fonts: string[];
};

export async function api<T>(path: string, init: { method?: string; body?: unknown; headers?: Record<string, string> } = {}): Promise<T> {
  const method = init.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json", ...(await authHeaders(method)), ...init.headers };
  const token = headers.Authorization;
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers,
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
      ...(usesCookieSession ? { credentials: "include" as const } : {}),
    });
  } catch {
    throw new ApiError(0, "Network error. Check your connection and try again.");
  }
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    if (res.status === 401 && (token || usesCookieSession)) onUnauthorized?.();
    const detail = data?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : res.status === 429
          ? "Too many attempts. Please wait a minute."
          : (detail?.message ?? "Request failed");
    throw new ApiError(res.status, message);
  }
  return data as T;
}

export const ROLE_LABEL: Record<Role, string> = {
  owner: "Owner",
  admin: "Admin",
  billing: "Billing",
  counter_staff: "Counter staff",
  platform_super_admin: "Platform admin",
};
