import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Pressable, Text, useWindowDimensions, View } from "react-native";

import { api, Counter } from "@/src/api";
import { useAuth } from "@/src/auth";
import { Chips, ErrorBox } from "@/src/components/forms";
import { StatusBadge, statusColors, VegMark } from "@/src/components/order-bits";
import { ScreenShell } from "@/src/components/screen-shell";
import { SetupChecklist } from "@/src/components/setup-checklist";
import { EmptyState, Skeleton } from "@/src/components/ui";
import { POLL_MS, useLiveUpdates, useNewTicketAlert } from "@/src/live";
import { WIDE_BREAKPOINT } from "@/src/navigation";
import { minutesAgo, NEXT_ACTION, NEXT_STATUS, STATUS_LABEL, Ticket, TicketStatus } from "@/src/orders";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

const COLUMNS: TicketStatus[] = ["new", "preparing", "ready", "served"];

// ORD-04/05: counter dashboard. Large touch targets for kitchen tablets; live via SSE with polling fallback.
export default function Orders() {
  const { user } = useAuth();
  const styles = useStyles();
  const qc = useQueryClient();
  const wide = useWindowDimensions().width >= WIDE_BREAKPOINT;
  const [counter, setCounter] = useState<string>("all");
  const [column, setColumn] = useState<TicketStatus>("new");
  const [error, setError] = useState<string | null>(null);
  const key = ["tickets", counter];
  const live = useLiveUpdates([["tickets"]]);
  const counters = useQuery({ queryKey: ["counters"], queryFn: () => api<Counter[]>("/counters") });
  const tickets = useQuery({
    queryKey: key,
    queryFn: () => api<Ticket[]>(`/tickets${counter === "all" ? "" : `?counter_id=${counter}`}`),
    refetchInterval: live ? 30_000 : POLL_MS,
  });
  useNewTicketAlert(tickets.data);

  // Optimistic status change; rolled back if the server rejects it (e.g. someone else moved it first).
  const advance = useMutation({
    mutationFn: (v: { id: string; status: TicketStatus }) => api<Ticket>(`/tickets/${v.id}`, { method: "PATCH", body: { status: v.status } }),
    onMutate: async (v) => {
      setError(null);
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<Ticket[]>(key);
      qc.setQueryData<Ticket[]>(key, (old) => old?.map((t) => (t.id === v.id ? { ...t, status: v.status, updated_at: new Date().toISOString() } : t)));
      return { prev };
    },
    onError: (e, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(key, ctx.prev);
      setError((e as Error).message);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["tickets"] }),
  });

  const isCounter = user?.role === "counter_staff";
  const byStatus = (s: TicketStatus) => (tickets.data ?? []).filter((t) => t.status === s);
  const counterOptions = [{ value: "all", label: isCounter ? "All my counters" : "All counters" }, ...(counters.data ?? []).map((c) => ({ value: c.id, label: c.name }))];

  return (
    <ScreenShell testID="orders-screen" title="Orders" subtitle={live ? "Live" : "Refreshing every 5 s"} navKey="orders" inTabs
      refreshing={tickets.isRefetching} onRefresh={() => void tickets.refetch()}
      toolbar={<Chips testIDPrefix="orders-counter" value={counter} onChange={setCounter} options={counterOptions} />}>
      <SetupChecklist />
      {isCounter && counters.data && !counters.data.length ? (
        <EmptyState testID="orders-no-counter" icon="account-alert-outline" title="No counter assigned" message="Ask your manager to assign you to a counter." />
      ) : tickets.isLoading ? (
        <View style={styles.cols}>{[0, 1, 2].map((i) => <Skeleton key={i} style={{ height: 180, flex: 1 }} />)}</View>
      ) : tickets.isError ? (
        <EmptyState testID="orders-error-state" icon="alert-circle-outline" title="Couldn't load tickets" message={(tickets.error as Error).message} />
      ) : (
        <>
          <ErrorBox message={error} testID="orders-error" />
          {!wide ? (
            <Chips testIDPrefix="orders-column" value={column} onChange={setColumn}
              options={COLUMNS.map((s) => ({ value: s, label: `${STATUS_LABEL[s]} (${byStatus(s).length})` }))} />
          ) : null}
          <View style={styles.cols}>
            {(wide ? COLUMNS : [column]).map((s) => (
              <Column key={s} status={s} tickets={byStatus(s)} showTitle={wide}
                onAdvance={(t) => advance.mutate({ id: t.id, status: NEXT_STATUS[t.status]! })} />
            ))}
          </View>
        </>
      )}
    </ScreenShell>
  );
}

function Column({ status, tickets, onAdvance, showTitle }: { status: TicketStatus; tickets: Ticket[]; onAdvance: (t: Ticket) => void; showTitle: boolean }) {
  const styles = useStyles();
  return (
    <View style={styles.col} testID={`orders-column-${status}-list`}>
      {showTitle ? <Text style={styles.colTitle}>{STATUS_LABEL[status]} · {tickets.length}</Text> : null}
      {!tickets.length ? <Text style={styles.none}>{status === "served" ? "Nothing served recently" : "No tickets"}</Text> : null}
      {tickets.map((t) => <TicketCard key={t.id} ticket={t} onAdvance={() => onAdvance(t)} />)}
    </View>
  );
}

function TicketCard({ ticket, onAdvance }: { ticket: Ticket; onAdvance: () => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const next = NEXT_STATUS[ticket.status];
  const nextColors = next ? statusColors(colors, next) : null;
  return (
    <View style={styles.card} testID={`ticket-${ticket.number}`}>
      <View style={styles.cardHead}>
        <Text style={styles.table}>Table {ticket.table_number}</Text>
        <StatusBadge status={ticket.status} testID={`ticket-${ticket.number}-status`} />
      </View>
      <Text style={styles.meta}>#{ticket.number} · Order {ticket.order_number} · {ticket.counter_name} · {minutesAgo(ticket.created_at)}</Text>
      {ticket.lines.map((l, i) => (
        <View key={i} style={styles.line}>
          <VegMark veg={l.is_veg} />
          <View style={styles.flex}>
            <Text style={styles.lineText}><Text style={styles.qty}>{l.qty} ×</Text> {l.name}</Text>
            {l.note ? <Text style={styles.note}>“{l.note}”</Text> : null}
          </View>
        </View>
      ))}
      {next && nextColors ? (
        <Pressable testID={`ticket-${ticket.number}-advance`} onPress={onAdvance}
          style={({ pressed }) => [styles.action, { backgroundColor: nextColors.bg, opacity: pressed ? 0.85 : 1 }]}>
          <Text style={[styles.actionText, { color: nextColors.fg }]}>{NEXT_ACTION[ticket.status]}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  cols: { flexDirection: "row", gap: spacing.lg, alignItems: "flex-start" },
  col: { flex: 1, gap: spacing.md, minWidth: 0 },
  colTitle: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  none: { fontSize: fontSize.base, color: c.muted, paddingVertical: spacing.lg },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.sm },
  cardHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.sm },
  table: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  meta: { fontSize: fontSize.sm, color: c.muted },
  line: { flexDirection: "row", alignItems: "flex-start", gap: spacing.sm, paddingTop: spacing.xs },
  flex: { flex: 1 },
  lineText: { fontSize: fontSize.lg, color: c.onSurface },
  qty: { fontWeight: "800" },
  note: { fontSize: fontSize.base, fontStyle: "italic", color: c.onSurfaceTertiary },
  action: { minHeight: 56, borderRadius: radius.md, alignItems: "center", justifyContent: "center", marginTop: spacing.sm },
  actionText: { fontSize: fontSize.lg, fontWeight: "800" },
}));
