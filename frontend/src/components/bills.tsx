import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Linking, Platform, Share, Text, TextInput, View } from "react-native";

import { api, downloadFile, formatPaise } from "@/src/api";
import { Btn } from "@/src/components/confirmation-queue";
import { Chips, ErrorBox, Sheet } from "@/src/components/forms";
import { Button } from "@/src/components/ui";
import type { Order, TableSession } from "@/src/orders";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";
import { toastError, toastOk } from "@/src/toast";

export type Bill = {
  id: string; number: number; session_id: string; table_number: number; status: "ISSUED" | "VOID";
  lines: { order_number: number; name: string; qty: number; total_paise: number; tax_rate: number; member_name: string | null }[];
  items_subtotal_paise: number; tax_paise: number; service_charge_paise: number; round_off_paise: number; total_paise: number;
  paid_paise: number; balance_paise: number;
  payments: { method: string; amount_paise: number; refunded_paise: number; recorded_at: string; online_payment_id: string | null }[];
  refunds: { payment_index: number; amount_paise: number; reason: string }[];
  per_person: { name: string; total_paise: number }[]; issued_at: string; void_reason: string | null; already_completed: boolean;
};
type ShareOut = { url: string; expires_at: string; text: string; whatsapp_url: string; sms_url: string };

function useBillAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { path: string; body?: unknown; done?: string }) => api<unknown>(v.path, { method: "POST", body: v.body ?? {} }),
    onSuccess: (_d, v) => toastOk(v.done ?? "Done"),
    onError: (e) => toastError(e),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["live-orders"] });
      void qc.invalidateQueries({ queryKey: ["bills"] });
      void qc.invalidateQueries({ queryKey: ["online-payments"] });
    },
  });
}

type Flagged = { id: string; order_number: number; table_number: number; member_name: string | null; amount_paise: number; received_paise: number; flag: string };
const FLAG_LABEL: Record<string, string> = {
  AMOUNT_MISMATCH: "Amount doesn't match the order", PAID_AFTER_EXPIRY: "Paid after expiry", PAID_AFTER_FAILURE: "Paid after a failed attempt",
  ORDER_REJECTED: "Paid, but the order was rejected",
};

// PAY-04/05: UPI payments that need a manual decision. Never released automatically.
export function FlaggedPayments() {
  const styles = useStyles();
  const act = useBillAction();
  const [refunding, setRefunding] = useState<Flagged | null>(null);
  const q = useQuery({ queryKey: ["online-payments"], queryFn: () => api<Flagged[]>("/online-payments"), refetchInterval: 10_000 });
  if (!q.data?.length) return null;
  return (
    <View style={[styles.card, styles.flagged]} testID="flagged-payments">
      <Text style={styles.head}>UPI payments to check</Text>
      {q.data.map((f) => (
        <View key={f.id} style={styles.box} testID={`flagged-payment-${f.order_number}`}>
          <Text style={styles.meta}>Table {f.table_number} · Order {f.order_number}{f.member_name ? ` · ${f.member_name}` : ""} · {FLAG_LABEL[f.flag] ?? f.flag}</Text>
          <Text style={styles.meta}>Order {formatPaise(f.amount_paise)} · received {formatPaise(f.received_paise)}</Text>
          <View style={styles.wrap}>
            <Btn testID={`flagged-payment-${f.order_number}-refund`} label="Refund" onPress={() => setRefunding(f)} />
            {f.flag !== "ORDER_REJECTED" ? <Btn testID={`flagged-payment-${f.order_number}-release`} label="Release to counters" primary
              onPress={() => act.mutate({ path: `/online-payments/${f.id}/release`, done: "Released to the counters" })} /> : null}
          </View>
        </View>
      ))}
      <ErrorBox message={act.error ? (act.error as Error).message : null} testID="flagged-payments-error" />
      {refunding ? <ReasonSheet title={`Refund ${formatPaise(refunding.received_paise)} for order ${refunding.order_number}`} onClose={() => setRefunding(null)}
        onSubmit={(reason) => { act.mutate({ path: `/online-payments/${refunding.id}/refund`, body: { reason }, done: "Refund recorded" }); setRefunding(null); }} /> : null}
    </View>
  );
}

// PAY-07: refund part or all of a payment on a bill, with a reason.
function RefundSheet({ max, onSubmit, onClose }: { max: number; onSubmit: (amount: number, reason: string) => void; onClose: () => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const paise = Math.round(Number(amount || max / 100) * 100);
  return (
    <Sheet visible title="Refund payment" onClose={onClose} testID="refund-sheet"
      footer={<Button testID="refund-submit" label={`Refund ${formatPaise(paise)}`} variant="danger" onPress={() => reason.trim() && paise > 0 && onSubmit(paise, reason.trim())} />}>
      <TextInput testID="refund-amount" value={amount} onChangeText={(v) => setAmount(v.replace(/[^0-9.]/g, ""))} placeholder={(max / 100).toFixed(2)}
        keyboardType="decimal-pad" placeholderTextColor={colors.muted} style={styles.input} />
      <TextInput testID="refund-reason" value={reason} onChangeText={(v) => setReason(v.slice(0, 140))} placeholder="Reason (required)"
        placeholderTextColor={colors.muted} style={styles.input} />
    </Sheet>
  );
}

// Asks for a reason, then runs the action (cancel order / item, void bill). Reasons are audit-logged.
function ReasonSheet({ title, onSubmit, onClose }: { title: string; onSubmit: (reason: string) => void; onClose: () => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [reason, setReason] = useState("");
  return (
    <Sheet visible title={title} onClose={onClose} testID="reason-sheet"
      footer={<Button testID="reason-submit" label="Confirm" variant="danger" onPress={() => reason.trim() && onSubmit(reason.trim())} />}>
      <TextInput testID="reason-input" value={reason} onChangeText={(v) => setReason(v.slice(0, 140))} placeholder="Reason (required)"
        placeholderTextColor={colors.muted} style={styles.input} autoFocus />
    </Sheet>
  );
}

// On an unbilled table: "Complete order" (one bill, exactly once) and cancellations.
export function SessionActions({ session }: { session: TableSession }) {
  const styles = useStyles();
  const act = useBillAction();
  const [ask, setAsk] = useState<{ title: string; path: string } | null>(null);
  const cancellable = (o: Order) => o.state === "RELEASED" || o.state === "AWAITING_CONFIRMATION";
  return (
    <View style={styles.box}>
      {session.orders.filter(cancellable).map((o) => (
        <View key={o.id} style={styles.wrap}>
          <Btn testID={`billing-cancel-order-${o.number}`} label={`Cancel order ${o.number}`} onPress={() => setAsk({ title: `Cancel order ${o.number}`, path: `/orders/${o.id}/cancel` })} />
          {o.state === "RELEASED" && o.lines.length > 1 ? o.lines.map((l, i) => l.cancelled ? null : (
            <Btn key={i} testID={`billing-cancel-line-${o.number}-${i}`} label={`× ${l.qty} ${l.name}`}
              onPress={() => setAsk({ title: `Cancel ${l.qty} × ${l.name}`, path: `/orders/${o.id}/lines/${i}/cancel` })} />
          )) : null}
        </View>
      ))}
      <ErrorBox message={act.error ? (act.error as Error).message : null} testID={`billing-session-error-${session.table_number}`} />
      <Button testID={`billing-complete-${session.table_number}`} label={session.status === "correcting" ? "Re-issue bill" : "Complete order"} icon="receipt"
        loading={act.isPending} onPress={() => act.mutate({ path: "/bills", body: { session_id: session.id }, done: `Table ${session.table_number} billed` })} />
      {ask ? <ReasonSheet title={ask.title} onClose={() => setAsk(null)} onSubmit={(reason) => { act.mutate({ path: ask.path, body: { reason }, done: "Cancelled" }); setAsk(null); }} /> : null}
    </View>
  );
}

export function BillsList() {
  const styles = useStyles();
  const q = useQuery({ queryKey: ["bills"], queryFn: () => api<Bill[]>("/bills") });
  if (!q.data?.length) return null;
  return (
    <View style={styles.list} testID="bills-list">
      <Text style={styles.title}>Bills</Text>
      <View style={styles.grid}>{q.data.map((b) => <BillCard key={b.id} bill={b} />)}</View>
    </View>
  );
}

function BillCard({ bill }: { bill: Bill }) {
  const styles = useStyles();
  const act = useBillAction();
  const [method, setMethod] = useState<"CASH" | "UPI" | "CARD">("CASH");
  const [amount, setAmount] = useState("");
  const [voiding, setVoiding] = useState(false);
  const [share, setShare] = useState<ShareOut | null>(null);
  const [phone, setPhone] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [refundIdx, setRefundIdx] = useState<number | null>(null);
  const live = bill.status === "ISSUED";
  const pay = () => {
    const paise = Math.round(Number(amount || bill.balance_paise / 100) * 100);
    act.mutate({ path: `/bills/${bill.id}/payments`, body: { method, amount_paise: paise }, done: "Payment recorded" }, { onSuccess: () => setAmount("") });
  };
  const makeLink = async () => {
    setError(null);
    try {
      setShare(await api<ShareOut>(`/bills/${bill.id}/share`, { method: "POST", body: phone.trim() ? { phone: phone.trim() } : {} }));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const copy = async (text: string) => {
    if (Platform.OS === "web" && globalThis.navigator?.clipboard) await globalThis.navigator.clipboard.writeText(text);
    else await Share.share({ message: text });
  };
  return (
    <View style={[styles.card, !live && styles.void]} testID={`bill-${bill.number}`}>
      <View style={styles.row}>
        <Text style={styles.head}>Bill #{bill.number} · Table {bill.table_number}</Text>
        <Text style={styles.head}>{formatPaise(bill.total_paise)}</Text>
      </View>
      <Text style={styles.meta}>
        {live ? `Paid ${formatPaise(bill.paid_paise)} · Balance ${formatPaise(bill.balance_paise)}` : `Void: ${bill.void_reason ?? ""}`}
        {bill.per_person.length > 1 ? ` · ${bill.per_person.map((p) => `${p.name} ${formatPaise(p.total_paise)}`).join(", ")}` : ""}
      </Text>
      {bill.payments.map((p, i) => (
        <View key={i} style={styles.wrap} testID={`bill-${bill.number}-payment-${i}`}>
          <Text style={[styles.meta, styles.amount]}>{p.online_payment_id ? "UPI (paid with order)" : p.method} {formatPaise(p.amount_paise)}
            {p.refunded_paise ? ` · refunded ${formatPaise(p.refunded_paise)}` : ""}</Text>
          {live && p.amount_paise > p.refunded_paise ? <Btn testID={`bill-${bill.number}-refund-${i}`} label="Refund" onPress={() => setRefundIdx(i)} /> : null}
        </View>
      ))}
      <View style={styles.wrap}>
        <Btn testID={`bill-${bill.number}-pdf`} label="PDF" onPress={() => void downloadFile(`/bills/${bill.id}/pdf`, `bill-${bill.number}.pdf`).catch((e) => setError((e as Error).message))} />
        {live ? <Btn testID={`bill-${bill.number}-void`} label="Void & correct" onPress={() => setVoiding(true)} /> : null}
      </View>
      {live && bill.balance_paise > 0 ? (
        <View style={styles.wrap}>
          <Chips testIDPrefix={`bill-${bill.number}-method`} value={method} onChange={setMethod}
            options={[{ value: "CASH", label: "Cash" }, { value: "UPI", label: "UPI" }, { value: "CARD", label: "Card" }]} />
          <TextInput testID={`bill-${bill.number}-amount`} value={amount} onChangeText={(v) => setAmount(v.replace(/[^0-9.]/g, ""))}
            placeholder={(bill.balance_paise / 100).toFixed(2)} keyboardType="decimal-pad" style={[styles.input, styles.amount]} />
          <Btn testID={`bill-${bill.number}-pay`} label="Record payment" primary onPress={pay} disabled={act.isPending} />
        </View>
      ) : null}
      {live ? (
        <View style={styles.wrap}>
          <TextInput testID={`bill-${bill.number}-phone`} value={phone} onChangeText={setPhone} placeholder="Customer phone (optional)"
            keyboardType="phone-pad" style={[styles.input, styles.amount]} />
          <Btn testID={`bill-${bill.number}-share`} label={share ? "New link" : "Share"} onPress={() => void makeLink()} />
        </View>
      ) : null}
      {share ? (
        <View style={styles.box} testID={`bill-${bill.number}-share-box`}>
          <Text selectable style={styles.link}>{share.url}</Text>
          <Text style={styles.meta}>Link expires {new Date(share.expires_at).toLocaleDateString()}</Text>
          <View style={styles.wrap}>
            <Btn testID={`bill-${bill.number}-whatsapp`} label="WhatsApp" onPress={() => void Linking.openURL(share.whatsapp_url)} />
            <Btn testID={`bill-${bill.number}-sms`} label="SMS" onPress={() => void Linking.openURL(share.sms_url)} />
            <Btn testID={`bill-${bill.number}-copy`} label="Copy link" onPress={() => void copy(share.url)} />
          </View>
        </View>
      ) : null}
      <ErrorBox message={error ?? (act.error ? (act.error as Error).message : null)} testID={`bill-${bill.number}-error`} />
      {refundIdx !== null ? <RefundSheet max={bill.payments[refundIdx].amount_paise - bill.payments[refundIdx].refunded_paise} onClose={() => setRefundIdx(null)}
        onSubmit={(amount_paise, reason) => { act.mutate({ path: `/bills/${bill.id}/payments/${refundIdx}/refunds`, body: { amount_paise, reason }, done: "Refund recorded" }); setRefundIdx(null); }} /> : null}
      {voiding ? <ReasonSheet title={`Void bill #${bill.number}`} onClose={() => setVoiding(false)}
        onSubmit={(reason) => { act.mutate({ path: `/bills/${bill.id}/void`, body: { reason }, done: `Bill #${bill.number} voided. Correct the orders, then re-issue.` }); setVoiding(false); }} /> : null}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  list: { gap: spacing.md },
  title: { fontSize: fontSize.xl, fontWeight: "800", color: c.onSurface },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: spacing.lg },
  card: { flexGrow: 1, flexBasis: 320, gap: spacing.sm, padding: spacing.lg, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, backgroundColor: c.surfaceSecondary },
  void: { opacity: 0.6 },
  flagged: { borderColor: c.warning, borderWidth: 2 },
  row: { flexDirection: "row", justifyContent: "space-between", gap: spacing.sm },
  wrap: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm, alignItems: "center" },
  box: { gap: spacing.sm, paddingTop: spacing.sm, borderTopWidth: 1, borderTopColor: c.divider },
  head: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  meta: { fontSize: fontSize.sm, color: c.muted },
  link: { fontSize: fontSize.sm, color: c.brandPrimary },
  input: { height: 48, paddingHorizontal: spacing.md, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, color: c.onSurface, fontSize: fontSize.base, backgroundColor: c.surface },
  amount: { flex: 1, minWidth: 120 },
}));
