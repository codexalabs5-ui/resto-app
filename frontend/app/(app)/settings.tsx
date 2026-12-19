import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { Text, View } from "react-native";

import { api, formatPaise, ROLE_LABEL, Subscription } from "@/src/api";
import { useAuth } from "@/src/auth";
import { Chips, ErrorBox } from "@/src/components/forms";
import { PresenceSettings } from "@/src/components/presence-settings";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button } from "@/src/components/ui";
import { fontSize, makeStyles, radius, spacing } from "@/src/theme";
import { toastError, toastOk } from "@/src/toast";

export default function Settings() {
  const { user, logout } = useAuth();
  const router = useRouter();
  const styles = useStyles();
  if (!user) return null;
  const rows: [string, string, string][] = [
    ["Name", user.name, "settings-name"],
    ["Email", user.email, "settings-email"],
    ...(user.phone ? [["Mobile", user.phone, "settings-phone"] as [string, string, string]] : []),
    ["Role", ROLE_LABEL[user.role], "settings-role"],
    ["Restaurant", user.tenant_name ?? "Platform (all restaurants)", "settings-tenant"],
  ];
  return (
    <ScreenShell testID="settings-screen" title="Settings" subtitle="Your account" navKey="settings">
      <View style={styles.card}>
        {rows.map(([k, v, id], i) => (
          <View key={k} style={[styles.row, i > 0 && styles.divider]}>
            <Text style={styles.key}>{k}</Text>
            <Text style={styles.value} testID={id} numberOfLines={1}>
              {v}
            </Text>
          </View>
        ))}
      </View>
      {["owner", "admin"].includes(user.role) ? <SubscriptionCard /> : null}
      {["owner", "admin", "billing"].includes(user.role) ? <SessionLength canEdit={user.role !== "billing"} /> : null}
      {["owner", "admin", "billing"].includes(user.role) ? <ServiceCharge canEdit={user.role !== "billing"} /> : null}
      {["owner", "admin", "billing"].includes(user.role) ? <PaymentSettings canEdit={user.role !== "billing"} /> : null}
      {["owner", "admin", "billing"].includes(user.role) ? <PresenceSettings canEdit={user.role !== "billing"} /> : null}
      <Button testID="settings-change-password" label="Change password" variant="secondary" icon="lock-reset" onPress={() => router.push("/change-password")} />
      <Button testID="settings-logout-button" label="Log out" variant="danger" icon="logout" onPress={() => void logout()} />
    </ScreenShell>
  );
}

// Ordering settings save optimistically (the chip changes at once) and roll back with an error toast if the server refuses.
function useSettingsSave() {
  const qc = useQueryClient();
  const key = ["ordering-settings"];
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api("/ordering-settings", { method: "PUT", body }),
    onMutate: async (body) => {
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData(key);
      qc.setQueryData(key, (old: object | undefined) => (old ? { ...old, ...body } : old));
      return { prev };
    },
    onError: (e, _b, ctx) => { qc.setQueryData(key, ctx?.prev); toastError(e); },
    onSuccess: () => toastOk("Settings saved"),
    onSettled: () => qc.invalidateQueries({ queryKey: key }),
  });
}

const SESSION_OPTIONS = [60, 120, 180, 240, 300, 360, 480, 720];

// Table session length (default 5 h). Owner/admin can change it; billing sees it.
function SessionLength({ canEdit }: { canEdit: boolean }) {
  const styles = useStyles();
  const q = useQuery({ queryKey: ["ordering-settings"], queryFn: () => api<{ session_expiry_minutes: number }>("/ordering-settings") });
  const save = useSettingsSave();
  if (!q.data) return null;
  const current = q.data.session_expiry_minutes;
  return (
    <View style={[styles.card, styles.pad]} testID="settings-session-length">
      <Chips label="Table session length" testIDPrefix="settings-session" value={current}
        onChange={(m) => canEdit && save.mutate({ session_expiry_minutes: m })}
        options={(SESSION_OPTIONS.includes(current) ? SESSION_OPTIONS : [...SESSION_OPTIONS, current]).map((m) => ({ value: m, label: `${m / 60} h` }))} />
      <Text style={styles.hint}>{"After this, a table's session stops taking orders and is flagged to billing. It's never deleted."}</Text>
      <ErrorBox message={save.error ? (save.error as Error).message : null} />
    </View>
  );
}

const SERVICE_OPTIONS = [0, 250, 500, 750, 1000];

// Service charge on the pre-tax item subtotal, added to new bills. Owner/admin edit; billing views.
function ServiceCharge({ canEdit }: { canEdit: boolean }) {
  const styles = useStyles();
  const q = useQuery({ queryKey: ["ordering-settings"], queryFn: () => api<{ service_charge_bps: number; service_charge_taxable: boolean }>("/ordering-settings") });
  const save = useSettingsSave();
  if (!q.data) return null;
  const current = q.data.service_charge_bps;
  return (
    <View style={[styles.card, styles.pad]} testID="settings-service-charge">
      <Chips label="Service charge" testIDPrefix="settings-service" value={current} onChange={(b) => canEdit && save.mutate({ service_charge_bps: b })}
        options={(SERVICE_OPTIONS.includes(current) ? SERVICE_OPTIONS : [...SERVICE_OPTIONS, current]).map((b) => ({ value: b, label: b ? `${b / 100}%` : "None" }))} />
      <Text style={styles.hint}>Applied to new bills on the item total before GST. Issued bills never change.</Text>
      <Chips label="GST on service charge" testIDPrefix="settings-service-taxable" value={q.data.service_charge_taxable ? "yes" : "no"}
        onChange={(v) => canEdit && save.mutate({ service_charge_taxable: v === "yes" })}
        options={[{ value: "no", label: "No GST" }, { value: "yes", label: "Charge GST" }]} />
      <Text style={styles.hint}>When on, GST is charged on the service charge at the highest GST rate of the billed items.</Text>
      <ErrorBox message={save.error ? (save.error as Error).message : null} />
    </View>
  );
}

type PayMode = "UPI_ONLY" | "PAY_LATER_ONLY" | "BOTH";
const EXPIRY_OPTIONS = [5, 10, 15, 20, 30];

// PAY-01/05: how customers pay, and how long an unpaid UPI order waits before it's cancelled.
function PaymentSettings({ canEdit }: { canEdit: boolean }) {
  const styles = useStyles();
  const q = useQuery({ queryKey: ["ordering-settings"], queryFn: () => api<{ payment_mode: PayMode; payment_expiry_minutes: number }>("/ordering-settings") });
  const save = useSettingsSave();
  if (!q.data) return null;
  const exp = q.data.payment_expiry_minutes;
  return (
    <View style={[styles.card, styles.pad]} testID="settings-payments">
      <Chips label="Customer payment" testIDPrefix="settings-payment-mode" value={q.data.payment_mode} onChange={(m) => canEdit && save.mutate({ payment_mode: m })}
        options={[{ value: "BOTH", label: "UPI now or pay later" }, { value: "UPI_ONLY", label: "UPI first only" }, { value: "PAY_LATER_ONLY", label: "Pay later only" }]} />
      <Chips label="Unpaid UPI order expires after" testIDPrefix="settings-payment-expiry" value={exp} onChange={(m) => canEdit && save.mutate({ payment_expiry_minutes: m })}
        options={(EXPIRY_OPTIONS.includes(exp) ? EXPIRY_OPTIONS : [...EXPIRY_OPTIONS, exp]).map((m) => ({ value: m, label: `${m} min` }))} />
      <Text style={styles.hint}>UPI orders go to the counters only after the payment is confirmed. Late payments are flagged on Billing for a refund or release.</Text>
      <ErrorBox message={save.error ? (save.error as Error).message : null} />
    </View>
  );
}

// S3a: the restaurant's plan, monthly charge and limits, as set by the platform admin (read-only here).
function SubscriptionCard() {
  const styles = useStyles();
  const q = useQuery({ queryKey: ["subscription"], queryFn: () => api<Subscription>("/subscription") });
  if (!q.data) return null;
  const { access: a, charges: c, usage } = q.data;
  const status = a.plan === "trial" ? `Free trial · ${a.days_left} days left` : a.plan === "paid" ? `Paid · renews in ${a.days_left} days`
    : a.days_left !== null ? `Free access · ${a.days_left} days left` : "Free access";
  const lim = c.plan?.limits;
  const use = (k: "tables" | "staff" | "counters", label: string) => `${usage[k]}${lim?.[k] != null ? ` of ${lim[k]}` : ""} ${label}`;
  return (
    <View style={[styles.card, styles.pad]} testID="settings-subscription">
      <Text style={styles.value}>Subscription</Text>
      <Text style={styles.hint} testID="settings-subscription-status">{a.live ? status : `${status} · QR ordering paused`}</Text>
      {c.lines.map((l, i) => (
        <View key={i} style={styles.subLine}>
          <Text style={styles.subLabel}>{l.label}</Text>
          <Text style={styles.subLabel}>{formatPaise(l.amount_paise)}</Text>
        </View>
      ))}
      <View style={styles.subLine}>
        <Text style={styles.value}>Monthly total</Text>
        <Text style={styles.value} testID="settings-subscription-total">{c.free ? "Free" : `${formatPaise(c.monthly_total_paise)} + GST`}</Text>
      </View>
      <Text style={styles.hint}>{[use("tables", "tables"), use("staff", "staff"), use("counters", "counters")].join(" · ")}</Text>
      <Text style={styles.hint}>To change your plan, contact us.</Text>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  subLine: { flexDirection: "row", justifyContent: "space-between", gap: spacing.md },
  subLabel: { fontSize: fontSize.base, color: c.onSurface },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border },
  row: { minHeight: 52, flexDirection: "row", alignItems: "center", paddingHorizontal: spacing.lg, gap: spacing.md },
  divider: { borderTopWidth: 1, borderTopColor: c.divider },
  key: { width: 110, fontSize: fontSize.base, color: c.muted },
  value: { flex: 1, fontSize: fontSize.base, color: c.onSurface, fontWeight: "600" },
  pad: { padding: spacing.lg, gap: spacing.sm },
  hint: { fontSize: fontSize.sm, color: c.muted },
}));
