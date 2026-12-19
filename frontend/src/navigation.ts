import { Platform } from "react-native";

import type { Role } from "@/src/api";

export const usesNativeTabs = Platform.OS === "ios" && parseInt(String(Platform.Version), 10) >= 26;

// Width at which the sidebar replaces bottom tabs (tablet / web).
export const WIDE_BREAKPOINT = 768;

export type NavKey = "plans" | "orders" | "billing" | "menu" | "tables" | "users" | "branding" | "settings" | "tenants";

export type NavItem = { key: NavKey; label: string; icon: string; href: string; roles: Role[] };

const STAFF: Role[] = ["owner", "admin", "billing", "counter_staff"];

// Single source of truth for which role sees which section (sidebar, tabs, More, screen guards).
export const NAV_ITEMS: NavItem[] = [
  { key: "tenants", label: "Restaurants", icon: "store-outline", href: "/tenants", roles: ["platform_super_admin"] },
  { key: "plans", label: "Plans & pricing", icon: "tag-outline", href: "/plans", roles: ["platform_super_admin"] },
  { key: "orders", label: "Orders", icon: "receipt-text-outline", href: "/orders", roles: STAFF },
  { key: "billing", label: "Billing", icon: "cash-register", href: "/billing", roles: ["owner", "admin", "billing"] },
  { key: "menu", label: "Menu", icon: "silverware-fork-knife", href: "/menu", roles: ["owner", "admin"] },
  { key: "tables", label: "Tables & QR", icon: "table-furniture", href: "/tables", roles: ["owner", "admin", "billing"] },
  { key: "users", label: "Users", icon: "account-group-outline", href: "/users", roles: ["owner", "admin"] },
  { key: "branding", label: "Branding", icon: "palette-outline", href: "/branding", roles: ["owner", "admin"] },
  {
    key: "settings",
    label: "Settings",
    icon: "cog-outline",
    href: "/settings",
    roles: [...STAFF, "platform_super_admin"],
  },
];

export const TAB_KEYS: NavKey[] = ["orders", "menu", "tables"];

export function canSee(role: Role | undefined, key: NavKey) {
  return !!role && !!NAV_ITEMS.find((i) => i.key === key)?.roles.includes(role);
}

export function homeFor(role: Role) {
  return role === "platform_super_admin" ? "/tenants" : "/orders";
}
