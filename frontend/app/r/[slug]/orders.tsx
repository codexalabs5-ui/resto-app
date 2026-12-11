import { useQuery } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useEffect } from "react";
import { Linking, Platform, RefreshControl, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api, formatPaise } from "@/src/api";
import { CustomerError, CustomerHeader } from "@/src/components/customer";
import { StatusBadge, VegMark } from "@/src/components/order-bits";
import { GroupCtx, GuestGate, HostPanel } from "@/src/components/table-group";
import { Button, Skeleton } from "@/src/components/ui";
import { no404Retry, useTable } from "@/src/customer-table";
import { POLL_MS } from "@/src/live";
import { CustomerOrders, Order, PaymentBrief, PublicMenu, timeOf } from "@/src/orders";
import { toastError } from "@/src/toast";
import { fontSize, makeStyles, radius, setBrand, spacing } from "@/src/theme";


// CUS-07/08: order status for this table's session (refreshes every few seconds), and "Order more".
export default function CustomerOrdersScreen() {
  const { slug, t } = useLocalSearchParams<{ slug: string; t?: string }>();
  const router = useRouter();
  const styles = useStyles();
  const insets = useSafeAreaInsets();
  const params = `slug=${encodeURIComponent(slug ?? "")}&t=${encodeURIComponent(t ?? "")}`;
  const tbl = useTable(slug, t);
  const menu = useQuery({ queryKey: ["public", "menu", slug, t], queryFn: () => api<PublicMenu>(`/public/menu?${params}`), retry: no404Retry });
  const orders = useQuery({
    queryKey: ["public", "orders", slug, t, tbl.token],
    queryFn: () => api<CustomerOrders>(`/public/orders?${params}`, { headers: tbl.headers }),
    enabled: tbl.ready,
    refetchInterval: POLL_MS,
    retry: no404Retry,
  });
  const st = tbl.state.data;
  const ctx: GroupCtx | null = st ? { params, headers: tbl.headers, state: st, refresh: tbl.refresh, saveToken: tbl.saveToken } : null;
  useEffect(() => {
    if (menu.data) setBrand(menu.data.restaurant.theme);
  }, [menu.data]);

  if (!slug || !t) return <CustomerError message="This table link is missing its code. Please scan the QR code on your table again." />;
  const failed = menu.error ?? orders.error;
  if (failed) return <CustomerError message={(failed as Error).message} />;
  if (!menu.data || !orders.data) return (
    <View style={[styles.root, styles.list]} testID="customer-loading">
      {[0, 1, 2].map((i) => <Skeleton key={i} style={{ height: 120 }} />)}
    </View>
  );
  const list = [...orders.data.orders].reverse(); // newest first

  return (
    <View style={styles.root} testID="customer-orders-screen">
      <CustomerHeader menu={menu.data} />
      {ctx?.state.host ? <HostPanel ctx={ctx} showMembers /> : ctx?.state.blocked && ctx.state.blocked !== "join_required" ? <GuestGate ctx={ctx} /> : null}
      <ScrollView contentContainerStyle={styles.list} refreshControl={<RefreshControl refreshing={orders.isRefetching} onRefresh={() => void orders.refetch()} />}>
        <Text style={styles.title}>Your orders</Text>
        {!list.length ? (
          <Text style={styles.empty} testID="customer-orders-empty">No orders on this table yet.</Text>
        ) : (
          <>
            {list.map((o) => <OrderCard key={o.id} order={o} mine={o.member_id === st?.me?.id} onPay={async () => {
              try { // a new attempt on the same order (idempotent per tap); the old attempt is replaced
                const key = (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^A-Za-z0-9_-]/g, "");
                const p = await api<PaymentBrief>(`/public/orders/${o.id}/retry-payment?${params}`, { method: "POST", headers: tbl.headers, body: { idempotency_key: key } });
                if (Platform.OS === "web") globalThis.location?.assign(p.redirect_url);
                else void Linking.openURL(p.redirect_url);
              } catch (e) {
                toastError(e);
                void orders.refetch();
              }
            }} />)}
            <View style={styles.total} testID="customer-session-total">
              <Text style={styles.totalLabel}>Table total so far (incl. GST)</Text>
              <Text style={styles.totalValue}>{formatPaise(orders.data.session_total_paise)}</Text>
              {orders.data.per_person.length > 1 ? orders.data.per_person.map((p) => (
                <View key={p.member_id} style={styles.person} testID={`customer-person-${p.member_id}`}>
                  <Text style={styles.personName}>{p.name}</Text>
                  <Text style={styles.personName}>{formatPaise(p.total_paise)}</Text>
                </View>
              )) : null}
              <Text style={styles.muted}>Orders waiting for payment or confirmation aren&apos;t counted yet. UPI payments made with an order are credited on your final bill.</Text>
            </View>
          </>
        )}
        <Text style={styles.muted}>This page updates by itself.</Text>
      </ScrollView>
      <View style={[styles.bar, { paddingBottom: insets.bottom + spacing.md }]}>
        <Button testID="customer-order-more-button" label="Order more" icon="plus" onPress={() =>
          router.canGoBack() ? router.back() : router.replace(`/r/${slug}?t=${encodeURIComponent(t)}` as never)} />
      </View>
    </View>
  );
}

function OrderCard({ order, mine, onPay }: { order: Order; mine: boolean; onPay: () => Promise<void> }) {
  const styles = useStyles();
  return (
    <View style={styles.card} testID={`customer-order-${order.number}`}>
      <View style={styles.cardHead}>
        <View style={styles.flex}>
          <Text style={styles.orderNo}>Order #{order.number}</Text>
          <Text style={styles.muted}>{order.member_name ? `${order.member_name} · ` : ""}Placed at {timeOf(order.created_at)}</Text>
        </View>
        {order.state === "RELEASED" ? <StatusBadge status={order.status} large testID={`customer-order-${order.number}-status`} /> : null}
      </View>
      {order.state === "PENDING_PAYMENT" ? (
        <View style={styles.payRow}>
          <Text style={styles.waiting} testID={`customer-order-${order.number}-pending-payment`}>{order.payment_status === "FAILED" ? "Payment failed" : "Waiting for UPI payment"}</Text>
          {mine ? <Button testID={`customer-order-${order.number}-pay`} label={order.payment_status === "FAILED" ? "Retry payment" : "Pay now"} variant="secondary" onPress={() => void onPay()} /> : null}
        </View>
      ) : order.state === "PAYMENT_HOLD" ? (
        <Text style={styles.waiting} testID={`customer-order-${order.number}-payment-hold`}>Payment received. The staff are checking it.</Text>
      ) : order.state === "AWAITING_CONFIRMATION" ? (
        <Text style={styles.waiting} testID={`customer-order-${order.number}-awaiting`}>{order.payment_status === "PAID" ? "Paid. " : ""}Waiting for staff to confirm</Text>
      ) : order.state === "REJECTED" || order.state === "CANCELLED" ? (
        <Text style={styles.rejected} testID={`customer-order-${order.number}-rejected`}>{order.state === "REJECTED" ? "Not accepted" : "Cancelled"}{order.reject_reason || order.cancel_reason ? `: ${order.reject_reason ?? order.cancel_reason}` : ""}</Text>
      ) : order.payment_status === "PAID" ? (
        <Text style={styles.muted} testID={`customer-order-${order.number}-paid`}>Paid with UPI</Text>
      ) : null}
      {order.state !== "RELEASED" ? (
        <View style={styles.ticket}>
          {order.lines.map((l, i) => (
            <View key={i} style={styles.line}>
              <VegMark veg={l.is_veg} />
              <Text style={styles.lineText}>{l.qty} × {l.name}</Text>
            </View>
          ))}
        </View>
      ) : null}
      {order.tickets.map((tk) => (
        <View key={tk.id} style={styles.ticket}>
          <View style={styles.ticketHead}>
            <Text style={styles.counter}>{tk.counter_name}</Text>
            <StatusBadge status={tk.status} />
          </View>
          {tk.lines.map((l, i) => (
            <View key={i} style={styles.line}>
              <VegMark veg={l.is_veg} />
              <Text style={styles.lineText}>{l.qty} × {l.name}{l.note ? <Text style={styles.note}>  “{l.note}”</Text> : null}</Text>
            </View>
          ))}
        </View>
      ))}
      <View style={styles.cardFoot}>
        <Text style={styles.muted}>Items {formatPaise(order.subtotal_paise)} + GST {formatPaise(order.tax_paise)}</Text>
        <Text style={styles.orderTotal}>{formatPaise(order.total_paise)}</Text>
      </View>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  center: { flex: 1, alignItems: "center", justifyContent: "center", backgroundColor: c.surface },
  flex: { flex: 1 },
  list: { padding: spacing.lg, gap: spacing.lg, maxWidth: 720, width: "100%", alignSelf: "center" },
  title: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  empty: { fontSize: fontSize.lg, color: c.muted, paddingVertical: spacing.xl, textAlign: "center" },
  muted: { fontSize: fontSize.sm, color: c.muted },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.md },
  cardHead: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  orderNo: { fontSize: fontSize.xl, fontWeight: "800", color: c.onSurface },
  ticket: { gap: spacing.xs, paddingTop: spacing.sm, borderTopWidth: 1, borderTopColor: c.divider },
  ticketHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  counter: { fontSize: fontSize.sm, fontWeight: "700", color: c.muted, textTransform: "uppercase" },
  line: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  lineText: { flex: 1, fontSize: fontSize.base, color: c.onSurface },
  note: { fontStyle: "italic", color: c.muted },
  cardFoot: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", borderTopWidth: 1, borderTopColor: c.divider, paddingTop: spacing.sm },
  orderTotal: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  total: { padding: spacing.lg, borderRadius: radius.md, backgroundColor: c.brandTertiary, gap: spacing.xs },
  totalLabel: { fontSize: fontSize.base, fontWeight: "700", color: c.onBrandTertiary },
  totalValue: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  bar: { paddingHorizontal: spacing.lg, paddingTop: spacing.md, backgroundColor: c.surfaceSecondary, borderTopWidth: 1, borderTopColor: c.border },
  person: { flexDirection: "row", justifyContent: "space-between" },
  personName: { fontSize: fontSize.base, fontWeight: "600", color: c.onSurface },
  waiting: { alignSelf: "flex-start", backgroundColor: c.warning, color: c.onWarning, fontWeight: "800", fontSize: fontSize.base, paddingHorizontal: spacing.md, paddingVertical: spacing.xs, borderRadius: radius.pill },
  payRow: { flexDirection: "row", alignItems: "center", gap: spacing.md, flexWrap: "wrap" },
  rejected: { fontSize: fontSize.base, fontWeight: "700", color: c.error },
}));
