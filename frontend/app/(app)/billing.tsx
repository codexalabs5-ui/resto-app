import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Text, View } from "react-native";

import { api, formatPaise } from "@/src/api";
import { BillsList, FlaggedPayments, SessionActions } from "@/src/components/bills";
import { Btn, ConfirmationQueue } from "@/src/components/confirmation-queue";
import { ErrorBox } from "@/src/components/forms";
import { StatusBadge } from "@/src/components/order-bits";
import { ScreenShell } from "@/src/components/screen-shell";
import { EmptyState, Skeleton } from "@/src/components/ui";
import { POLL_MS, useLiveUpdates } from "@/src/live";
import { minutesAgo, TableSession, timeOf } from "@/src/orders";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

// Billing: confirmation queue, open and overdue tables with running totals (Complete order), and bills.
export default function Billing() {
  const styles = useStyles();
  const live = useLiveUpdates([["live-orders"], ["presence-queue"], ["bills"]]);
  const q = useQuery({ queryKey: ["live-orders"], queryFn: () => api<TableSession[]>("/orders/live"), refetchInterval: live ? 30_000 : POLL_MS });
  const expired = q.data?.filter((s) => s.expired).length ?? 0;
  return (
    <ScreenShell testID="billing-screen" title="Billing" navKey="billing" refreshing={q.isRefetching} onRefresh={() => void q.refetch()}
      subtitle={`${q.data?.length ?? 0} open tables${expired ? ` · ${expired} expired` : ""} · ${live ? "Live" : "Refreshing every 5 s"}`}>
      <ConfirmationQueue live={live} />
      <FlaggedPayments />
      {q.isLoading ? (
        <View style={styles.grid}>{[0, 1, 2].map((i) => <Skeleton key={i} style={{ height: 160, minWidth: 280, flex: 1 }} />)}</View>
      ) : q.isError ? (
        <EmptyState testID="billing-error-state" icon="alert-circle-outline" title="Couldn't load orders" message={(q.error as Error).message} />
      ) : !q.data?.length ? (
        <EmptyState testID="billing-empty-state" icon="cash-register" title="No open tables" message="Orders from table QR codes appear here." />
      ) : (
        <View style={styles.grid}>{q.data.map((s) => <SessionCard key={s.id} session={s} />)}</View>
      )}
      <BillsList />
    </ScreenShell>
  );
}

function SessionCard({ session }: { session: TableSession }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.card, session.expired && { borderColor: colors.warning, borderWidth: 2 }]} testID={`billing-session-table-${session.table_number}`}>
      <View style={styles.head}>
        <Text style={styles.table}>Table {session.table_number}</Text>
        <Text style={styles.total}>{formatPaise(session.total_paise)}</Text>
      </View>
      {session.expired ? (
        <View style={styles.flag} testID={`billing-session-expired-${session.table_number}`}>
          <Text style={styles.flagText}>{session.status === "correcting" ? "Bill voided: correct and re-issue." : `Overdue: session expired at ${timeOf(session.expires_at)}. Not billed yet.`}</Text>
        </View>
      ) : (
        <Text style={styles.meta}>Opened {minutesAgo(session.opened_at)} · open until {timeOf(session.expires_at)}</Text>
      )}
      {session.orders.map((o) => (
        <View key={o.id} style={styles.order}>
          <View style={styles.head}>
            <Text style={styles.orderNo}>Order {o.number} · {timeOf(o.created_at)}{o.member_name ? ` · ${o.member_name}` : ""}</Text>
            {o.state === "RELEASED" ? <StatusBadge status={o.status} /> : (
              <Text style={styles.meta}>{o.state === "REJECTED" ? "Rejected" : o.state === "CANCELLED" ? "Cancelled" : "Awaiting confirmation"}</Text>
            )}
          </View>
          <Text style={styles.meta} numberOfLines={3}>{o.lines.map((l) => `${l.qty} × ${l.name}`).join(", ")}</Text>
          <Text style={styles.orderTotal}>{formatPaise(o.total_paise)}</Text>
        </View>
      ))}
      {session.per_person.length > 1 ? (
        <View style={styles.order} testID={`billing-session-people-${session.table_number}`}>
          {session.per_person.map((p) => (
            <View key={p.member_id} style={styles.head}>
              <Text style={styles.meta}>{p.name}</Text>
              <Text style={styles.orderNo}>{formatPaise(p.total_paise)}</Text>
            </View>
          ))}
        </View>
      ) : null}
      <Members session={session} />
      <SessionActions session={session} />
    </View>
  );
}

// Staff can hand the host role to another approved member (e.g. the host left).
function Members({ session }: { session: TableSession }) {
  const styles = useStyles();
  const qc = useQueryClient();
  const setHost = useMutation({
    mutationFn: (memberId: string) => api(`/presence/sessions/${session.id}/host`, { method: "POST", body: { member_id: memberId } }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["live-orders"] }),
  });
  if (session.members.length < 2) return null;
  return (
    <View style={styles.order}>
      {session.members.map((m) => (
        <View key={m.id} style={styles.head} testID={`billing-member-${m.id}`}>
          <Text style={styles.meta}>{m.name} · {m.role === "HOST" ? "host" : m.status.toLowerCase()}</Text>
          {m.role !== "HOST" && m.status === "APPROVED" ? (
            <Btn testID={`billing-member-${m.id}-make-host`} label="Make host" onPress={() => setHost.mutate(m.id)} disabled={setHost.isPending} />
          ) : null}
        </View>
      ))}
      <ErrorBox message={setHost.error ? (setHost.error as Error).message : null} />
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  grid: { flexDirection: "row", flexWrap: "wrap", gap: spacing.lg },
  card: { flexGrow: 1, flexBasis: 300, backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.sm },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.sm },
  table: { fontSize: fontSize.xl, fontWeight: "800", color: c.onSurface },
  total: { fontSize: fontSize.xl, fontWeight: "800", color: c.onSurface },
  meta: { fontSize: fontSize.sm, color: c.muted },
  flag: { backgroundColor: c.warning, borderRadius: radius.sm, padding: spacing.sm },
  flagText: { color: c.onWarning, fontSize: fontSize.sm, fontWeight: "700" },
  order: { gap: spacing.xs, paddingTop: spacing.sm, borderTopWidth: 1, borderTopColor: c.divider },
  orderNo: { fontSize: fontSize.base, fontWeight: "700", color: c.onSurface },
  orderTotal: { fontSize: fontSize.base, fontWeight: "700", color: c.onSurface, alignSelf: "flex-end" },
}));
