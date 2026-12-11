import type { ResolvedTheme } from "@/src/theme";

// Milestones 3-4: customer ordering and live ticket types. Money is integer paise.
export type TicketStatus = "new" | "preparing" | "ready" | "served";
export const NEXT_STATUS: Partial<Record<TicketStatus, TicketStatus>> = { new: "preparing", preparing: "ready", ready: "served" };
export const STATUS_LABEL: Record<TicketStatus, string> = { new: "New", preparing: "Preparing", ready: "Ready", served: "Served" };
export const NEXT_ACTION: Partial<Record<TicketStatus, string>> = { new: "Start preparing", preparing: "Mark ready", ready: "Mark served" };

export type PublicItem = {
  id: string;
  name: string;
  description: string;
  category_id: string;
  price_paise: number;
  tax_rate: 5 | 18;
  price_with_tax_paise: number;
  is_veg: boolean;
  available: boolean;
  image_url: string | null;
};
export type PublicMenu = {
  restaurant: { name: string; slug: string; logo_url: string | null; primary_color: string | null; font: string;
    payment_options: ("UPI_NOW" | "PAY_LATER")[]; theme: ResolvedTheme };
  table: { number: number; name: string | null };
  categories: { id: string; name: string }[];
  items: PublicItem[];
};
export type TicketLine = { name: string; qty: number; note: string; is_veg: boolean };
export type TicketBrief = { id: string; number: number; counter_name: string; status: TicketStatus; lines: TicketLine[] };
export type OrderLine = TicketLine & { cancelled?: boolean; cancel_reason?: string | null; item_id: string; price_paise: number; tax_rate: number; subtotal_paise: number; tax_paise: number; total_paise: number };
export type OrderState = "RELEASED" | "AWAITING_CONFIRMATION" | "REJECTED" | "CANCELLED" | "PENDING_PAYMENT" | "PAYMENT_HOLD";
export type PaymentBrief = { id: string; status: "CREATED" | "PAID" | "FAILED" | "EXPIRED"; amount_paise: number; redirect_url: string; expires_at: string; order_state: OrderState | null; flag: string | null };
export type Member = {
  id: string;
  name: string;
  role: "HOST" | "GUEST";
  status: "PENDING" | "APPROVED" | "DECLINED" | "REMOVED";
  presence_ok: boolean;
  code_locked: boolean;
  requested_at: string | null;
};
export type TableState = {
  table: { number: number; name: string | null };
  session_open: boolean;
  host_name: string | null;
  me: Member | null;
  can_order: boolean;
  needs_name: boolean;
  needs_location: boolean;
  blocked: "join_required" | "pending" | "declined" | "removed" | null;
  host: { pending: Member[]; members: Member[]; join_code_expires_at: string | null } | null;
};
export type PersonTotal = { member_id: string; name: string; total_paise: number };
export type JoinRequest = Member & { session_id: string; table_number: number; host_name: string | null; reason: "timeout" | "host_away" };
export type Order = {
  id: string;
  number: number;
  table_number: number;
  created_at: string;
  state: OrderState;
  reject_reason: string | null;
  member_id: string | null;
  member_name: string | null;
  status: TicketStatus;
  lines: OrderLine[];
  subtotal_paise: number;
  tax_paise: number;
  total_paise: number;
  tickets: TicketBrief[];
  pay_first?: boolean;
  payment_id?: string | null;
  payment_status?: PaymentBrief["status"] | null;
  payment_flag?: string | null;
  presence_ok?: boolean | null;
  cancel_reason?: string | null;
};
export type CustomerOrders = { table: PublicMenu["table"]; session_open: boolean; session_total_paise: number; per_person: PersonTotal[]; orders: Order[] };
export type Ticket = TicketBrief & { order_number: number; table_number: number; counter_id: string; created_at: string; updated_at: string };
export type TableSession = {
  id: string;
  table_number: number;
  status: "open" | "expired" | "correcting";
  expired: boolean;
  opened_at: string;
  expires_at: string;
  total_paise: number;
  per_person: PersonTotal[];
  members: Member[];
  orders: Order[];
};

// Display-only copy of the server's GST rule (backend money.py is authoritative): half-up to the paisa per line.
export function lineTotals(pricePaise: number, qty: number, rate: number) {
  const subtotal = pricePaise * qty;
  const tax = Math.floor((subtotal * rate + 50) / 100);
  return { subtotal, tax, total: subtotal + tax };
}

export const timeOf = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function minutesAgo(iso: string) {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.floor(m / 60)} h ${m % 60} min ago`;
}
