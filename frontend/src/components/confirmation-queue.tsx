import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Pressable, Text, TextInput, View } from "react-native";

import { api, formatPaise } from "@/src/api";
import { ErrorBox } from "@/src/components/forms";
import { useChime } from "@/src/live";
import { JoinRequest, minutesAgo, Order, timeOf } from "@/src/orders";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";
import { toastError, toastOk } from "@/src/toast";

type Queue = { orders: Order[]; join_requests: JoinRequest[] };

// ORD-08 / CUS-11: orders waiting for a presence confirmation and join requests the host didn't answer.
export function ConfirmationQueue({ live }: { live: boolean }) {
  const styles = useStyles();
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["presence-queue"], queryFn: () => api<Queue>("/presence/queue"), refetchInterval: live ? 10_000 : 5000 });
  useChime(q.data ? [...q.data.orders.map((o) => o.id), ...q.data.join_requests.map((j) => j.id)] : undefined);
  const act = useMutation({
    mutationFn: (v: { path: string; body?: unknown }) => api(v.path, { method: "POST", body: v.body }),
    onMutate: () => setError(null),
    onSuccess: () => toastOk("Saved"),
    onError: (e) => { setError((e as Error).message); toastError(e); },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["presence-queue"] });
      void qc.invalidateQueries({ queryKey: ["live-orders"] });
    },
  });
  if (!q.data || (!q.data.orders.length && !q.data.join_requests.length)) return null;
  return (
    <View style={styles.box} testID="confirmation-queue">
      <Text style={styles.title}>Needs confirmation</Text>
      <ErrorBox message={error} testID="confirmation-queue-error" />
      {q.data.orders.map((o) => (
        <OrderRow key={o.id} order={o} busy={act.isPending}
          onConfirm={() => act.mutate({ path: `/presence/orders/${o.id}/confirm` })}
          onReject={(reason) => act.mutate({ path: `/presence/orders/${o.id}/reject`, body: { reason } })} />
      ))}
      {q.data.join_requests.map((j) => (
        <View key={j.id} style={styles.card} testID={`queue-join-${j.id}`}>
          <Text style={styles.head}>Table {j.table_number} · {j.name} wants to join</Text>
          <Text style={styles.meta}>
            {j.reason === "host_away" ? "The host's page is closed" : "The host hasn't answered"}{j.host_name ? ` (host: ${j.host_name})` : ""}
            {j.requested_at ? ` · ${minutesAgo(j.requested_at)}` : ""}
          </Text>
          <View style={styles.row}>
            <Btn testID={`queue-join-${j.id}-approve`} label="Approve" primary onPress={() => act.mutate({ path: `/presence/members/${j.id}/approve` })} />
            <Btn testID={`queue-join-${j.id}-decline`} label="Decline" onPress={() => act.mutate({ path: `/presence/members/${j.id}/decline` })} />
          </View>
        </View>
      ))}
    </View>
  );
}

function OrderRow({ order, onConfirm, onReject, busy }: { order: Order; onConfirm: () => void; onReject: (reason: string) => void; busy: boolean }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const unpaid = order.state === "PENDING_PAYMENT";
  const payment = !order.pay_first ? "Pay later" : order.payment_status === "PAID" ? "UPI paid" : "UPI payment pending";
  return (
    <View style={styles.card} testID={`queue-order-${order.number}`}>
      <Text style={styles.head}>Table {order.table_number} · Order {order.number} · {formatPaise(order.total_paise)}</Text>
      <Text style={styles.meta}>{order.member_name ?? "Guest"} · {timeOf(order.created_at)} · location not verified ·{" "}
        <Text style={order.payment_status === "PAID" ? styles.paid : styles.meta} testID={`queue-order-${order.number}-payment`}>{payment}</Text></Text>
      {unpaid ? <Text style={styles.meta}>Confirming records presence only. It goes to the counters once the UPI payment is confirmed.</Text> : null}
      <Text style={styles.items} numberOfLines={3}>{order.lines.map((l) => `${l.qty} × ${l.name}`).join(", ")}</Text>
      {rejecting ? (
        <View style={styles.row}>
          <TextInput testID={`queue-order-${order.number}-reason`} value={reason} onChangeText={(v) => setReason(v.slice(0, 140))}
            placeholder="Reason (shown to the customer)" placeholderTextColor={colors.muted} style={styles.input} />
          <Btn testID={`queue-order-${order.number}-reject-confirm`} label="Reject" danger onPress={() => reason.trim() && onReject(reason.trim())} />
        </View>
      ) : (
        <View style={styles.row}>
          <Btn testID={`queue-order-${order.number}-confirm`} label={unpaid ? "Confirm presence" : "Confirm"} primary onPress={onConfirm} disabled={busy || (unpaid && !!order.presence_ok)} />
          {!unpaid ? <Btn testID={`queue-order-${order.number}-reject`} label="Reject" onPress={() => setRejecting(true)} /> : null}
        </View>
      )}
    </View>
  );
}

export function Btn({ label, onPress, primary, danger, disabled, testID }: { label: string; onPress: () => void; primary?: boolean; danger?: boolean; disabled?: boolean; testID: string }) {
  const styles = useStyles();
  return (
    <Pressable testID={testID} onPress={onPress} disabled={disabled}
      style={[styles.btn, primary && styles.primary, danger && styles.danger, disabled && { opacity: 0.5 }]}>
      <Text style={[styles.btnText, (primary || danger) && styles.onPrimary]}>{label}</Text>
    </Pressable>
  );
}

const useStyles = makeStyles((c) => ({
  box: { gap: spacing.md, padding: spacing.lg, borderRadius: radius.md, borderWidth: 2, borderColor: c.warning, backgroundColor: c.surfaceSecondary },
  title: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  card: { gap: spacing.xs, paddingTop: spacing.sm, borderTopWidth: 1, borderTopColor: c.divider },
  head: { fontSize: fontSize.base, fontWeight: "800", color: c.onSurface },
  meta: { fontSize: fontSize.sm, color: c.muted },
  paid: { fontSize: fontSize.sm, color: c.success, fontWeight: "800" },
  items: { fontSize: fontSize.base, color: c.onSurface },
  row: { flexDirection: "row", gap: spacing.sm, alignItems: "center", flexWrap: "wrap", marginTop: spacing.xs },
  btn: { minHeight: 48, minWidth: 110, paddingHorizontal: spacing.lg, borderRadius: radius.md, borderWidth: 1, borderColor: c.brandPrimary, alignItems: "center", justifyContent: "center" },
  primary: { backgroundColor: c.brandPrimary },
  danger: { backgroundColor: c.error, borderColor: c.error },
  btnText: { fontSize: fontSize.base, fontWeight: "800", color: c.brandPrimary },
  onPrimary: { color: c.onBrandPrimary },
  input: { flex: 1, minWidth: 180, height: 48, paddingHorizontal: spacing.md, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, color: c.onSurface, fontSize: fontSize.base },
}));
