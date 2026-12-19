import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams } from "expo-router";
import { ReactNode, useState } from "react";
import { Text, View } from "react-native";

import { accessLabel } from "@/src/access";
import { AccessLink, api, Charge, formatPaise, paiseToInput, parseRupees, Plan, ROLE_LABEL, Tenant, TenantDetail } from "@/src/api";
import { Chips, Confirm, ErrorBox, Field, Sheet, SmallButton } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { ShareLinkSheet } from "@/src/components/share-link";
import { Button, EmptyState, Skeleton } from "@/src/components/ui";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";
import { toastError, toastOk } from "@/src/toast";

type Sheets = "access" | "price" | "charge" | "edit" | "suspend" | null;
const DAY = 86_400_000;
const inDays = (d: number) => new Date(Date.now() + d * DAY).toISOString();
const dateText = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "");
const MODE: Record<Tenant["payment_mode"], string> = { BOTH: "UPI + Pay later", UPI_ONLY: "UPI only", PAY_LATER_ONLY: "Pay later only" };
const EVENT: Record<string, string> = {
  tenant_signed_up: "Signed up", tenant_created: "Created by platform admin", tenant_edited: "Details edited",
  tenant_suspended: "Suspended", tenant_reactivated: "Reactivated", billing_changed: "Plan / access changed",
  charge_added: "Charge added", charge_removed: "Charge removed", email_verified: "Email verified",
  access_link_created: "Password link sent", invite_accepted: "Invite accepted (password set)",
};

// S3a: one restaurant in the platform admin console: access (trial / paid / free), plan, price, discount,
// extra charges, details, users and the change history. Every change asks for a reason.
export default function Restaurant() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const styles = useStyles();
  const { colors } = useTheme();
  const [sheet, setSheet] = useState<Sheets>(null);
  const [share, setShare] = useState<{ link: AccessLink; name: string; phone: string | null } | null>(null);
  const qc = useQueryClient();
  const sendLink = async (u: TenantDetail["users"][number]) => {
    try {
      const link = await api<AccessLink>(`/platform/tenants/${id}/users/${u.id}/access-link`, { method: "POST" });
      void qc.invalidateQueries({ queryKey: ["tenant", id] });
      setShare({ link, name: u.name, phone: u.phone });
    } catch (e) {
      toastError(e);
    }
  };
  const q = useQuery({ queryKey: ["tenant", id], queryFn: () => api<TenantDetail>(`/platform/tenants/${id}`) });
  const d = q.data;

  if (q.isLoading) return <ScreenShell title="Restaurant" navKey="tenants"><Skeleton style={{ height: 240 }} /></ScreenShell>;
  if (!d) {
    return (
      <ScreenShell title="Restaurant" navKey="tenants">
        <EmptyState testID="restaurant-error" icon="alert-circle-outline" title="Couldn't load this restaurant" message={(q.error as Error)?.message ?? ""} />
      </ScreenShell>
    );
  }
  const t = d.tenant;
  const a = t.access;
  const c = d.charges;
  const tag = accessLabel(t);
  const until = a?.plan === "trial" ? a.trial_ends_at : a?.plan === "paid" ? a.paid_until : a?.comp_until ?? null;

  return (
    <ScreenShell testID="restaurant-screen" title={t.name} subtitle={`/${t.slug}${d.city ? ` · ${d.city}` : ""}`} navKey="tenants"
      refreshing={q.isRefetching} onRefresh={() => void q.refetch()}>
      <Card title="Access" testID="restaurant-access-card">
        <Text style={[styles.big, { color: tag.tone === "bad" ? colors.error : colors.onSurface }]} testID="restaurant-access-status">{tag.text}</Text>
        <Text style={styles.muted}>
          {a?.live ? "Customers can order by QR." : "Customers can't order by QR right now."}
          {until ? ` Ends ${dateText(until)}.` : ""}
        </Text>
        <View style={styles.actions}>
          <SmallButton testID="restaurant-access-button" icon="calendar-edit" label="Change access" onPress={() => setSheet("access")} />
          <SmallButton testID="restaurant-suspend-button" icon={t.suspended ? "play-circle-outline" : "pause-circle-outline"}
            label={t.suspended ? "Reactivate" : "Suspend"} tone={t.suspended ? undefined : "danger"} onPress={() => setSheet("suspend")} />
        </View>
      </Card>

      <Card title="Charges" testID="restaurant-charges-card">
        {c.free ? <Text style={styles.freeNote}>On free access: nothing to pay while it lasts.</Text> : null}
        {c.lines.length ? c.lines.map((l, i) => (
          <View key={i} style={styles.line}>
            <Text style={styles.lineLabel}>{l.label}</Text>
            <Text style={[styles.lineAmt, l.amount_paise < 0 && { color: colors.success }]}>{formatPaise(l.amount_paise)}</Text>
          </View>
        )) : <Text style={styles.muted}>No plan assigned yet.</Text>}
        <View style={[styles.line, styles.total]}>
          <Text style={styles.totalLabel}>Monthly total</Text>
          <Text style={styles.totalAmt} testID="restaurant-monthly-total">{formatPaise(c.monthly_total_paise)}</Text>
        </View>
        <Text style={styles.muted}>+ GST on the invoice{c.discount && c.discount_active && c.discount.until ? ` · Discount until ${dateText(c.discount.until)}` : ""}</Text>
        {c.extra_charges.filter((x) => x.kind === "one_time").map((x) => (
          <Text key={x.id} style={styles.muted}>One-time: {x.name} {formatPaise(x.amount_paise)}</Text>
        ))}
        {c.note ? <Text style={styles.note}>Note: {c.note}</Text> : null}
        <View style={styles.actions}>
          <SmallButton testID="restaurant-price-button" icon="tag-outline" label="Plan, price & discount" onPress={() => setSheet("price")} />
          <SmallButton testID="restaurant-charge-button" icon="plus" label="Add charge" onPress={() => setSheet("charge")} />
        </View>
        {c.extra_charges.map((x) => <ChargeRow key={x.id} tenantId={t.id} charge={x} />)}
      </Card>

      <Card title="Details" testID="restaurant-details-card">
        <Text style={styles.muted}>Payments: {MODE[t.payment_mode]} · Joined {dateText(t.created_at)} · {d.source === "self_signup" ? "Signed up online" : "Added by admin"}</Text>
        <Text style={styles.muted}>
          {d.counts.tables} tables · {d.counts.staff} staff · {d.counts.counters} counters · {d.counts.menu_items} menu items · {d.counts.orders_30d} orders in 30 days
        </Text>
        {d.users.map((u) => (
          <View key={u.id} style={styles.chargeRow}>
            <Text style={[styles.user, styles.flex1]}>
              {u.name} · {ROLE_LABEL[u.role]} · {u.email}{u.phone ? ` · ${u.phone}` : ""}{u.disabled ? " · disabled" : ""}
              {u.invite_pending ? " · invite not accepted yet" : ""}
            </Text>
            {!u.disabled ? (
              <SmallButton testID={`restaurant-user-link-${u.email}`} icon={u.invite_pending ? "email-fast-outline" : "lock-reset"}
                label={u.invite_pending ? "Invite link" : "Reset link"} onPress={() => void sendLink(u)} />
            ) : null}
          </View>
        ))}
        <View style={styles.actions}>
          <SmallButton testID="restaurant-edit-button" icon="pencil-outline" label="Edit details" onPress={() => setSheet("edit")} />
        </View>
      </Card>

      <Card title="History" testID="restaurant-history-card">
        {d.history.map((h, i) => (
          <View key={i} style={styles.hist}>
            <Text style={styles.histTitle}>{EVENT[h.event] ?? h.event}{typeof h.meta.reason === "string" ? `: ${h.meta.reason}` : ""}</Text>
            <Text style={styles.muted}>{new Date(h.at).toLocaleString("en-IN")}{h.by ? ` · ${h.by}` : ""}</Text>
          </View>
        ))}
      </Card>

      {sheet === "access" ? <AccessSheet d={d} onClose={() => setSheet(null)} /> : null}
      {sheet === "price" ? <PriceSheet d={d} onClose={() => setSheet(null)} /> : null}
      {sheet === "charge" ? <ChargeSheet tenantId={t.id} onClose={() => setSheet(null)} /> : null}
      {sheet === "edit" ? <EditSheet d={d} onClose={() => setSheet(null)} /> : null}
      {sheet === "suspend" ? <SuspendConfirm tenant={t} onClose={() => setSheet(null)} /> : null}
      {share ? <ShareLinkSheet link={share.link} name={share.name} phone={share.phone} restaurantCode={t.slug} onClose={() => setShare(null)} /> : null}
    </ScreenShell>
  );
}

function Card({ title, children, testID }: { title: string; children: ReactNode; testID: string }) {
  const styles = useStyles();
  return <View style={styles.card} testID={testID}><Text style={styles.cardTitle}>{title}</Text>{children}</View>;
}

// One mutation helper: send, refresh this restaurant + the list, close the sheet.
function useSave(tenantId: string, onDone: () => void, ok: string) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["tenant", tenantId] });
      void qc.invalidateQueries({ queryKey: ["tenants"] });
      toastOk(ok);
      onDone();
    },
    onError: (e) => setError((e as Error).message),
  });
  return { save: (fn: () => Promise<unknown>) => { setError(null); m.mutate(fn); }, saving: m.isPending, error, setError };
}

function ReasonField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <Field label="Reason (kept in the history)" value={value} onChangeText={onChange} placeholder="e.g. Agreed on call, pilot restaurant" testID="reason-input" />;
}

const needReason = (r: string) => {
  if (r.trim().length < 3) throw new Error("Please write a short reason.");
  return r.trim();
};

function AccessSheet({ d, onClose }: { d: TenantDetail; onClose: () => void }) {
  const [plan, setPlan] = useState<"trial" | "paid" | "comp">(d.tenant.access?.plan === "trial" ? "paid" : d.tenant.access?.plan ?? "paid");
  const [days, setDays] = useState<number>(30);
  const [reason, setReason] = useState("");
  const { save, saving, error } = useSave(d.tenant.id, onClose, "Access updated");
  const options = [7, 30, 90, 180, 365].map((n) => ({ value: n, label: n === 365 ? "1 year" : `${n} days` }));
  return (
    <Sheet visible title="Change access" onClose={onClose} testID="access-sheet"
      footer={<Button testID="access-save-button" label="Save" loading={saving} onPress={() => save(() => api(`/platform/tenants/${d.tenant.id}/billing`, {
        method: "PUT", body: { reason: needReason(reason), access: { plan, until: plan === "comp" && days === 0 ? null : inDays(days) } },
      }))} />}>
      <Chips label="Access" testIDPrefix="access-plan" value={plan} onChange={setPlan} options={[
        { value: "paid", label: "Paid (payment received)" }, { value: "trial", label: "Free trial" }, { value: "comp", label: "Free access" },
      ]} />
      <Chips label={plan === "paid" ? "Paid for" : plan === "trial" ? "Trial for" : "Free for"} testIDPrefix="access-days" value={days} onChange={setDays}
        options={plan === "comp" ? [...options, { value: 0, label: "No end date" }] : options} />
      <ReasonField value={reason} onChange={setReason} />
      <ErrorBox message={error} testID="access-error" />
    </Sheet>
  );
}

function PriceSheet({ d, onClose }: { d: TenantDetail; onClose: () => void }) {
  const c = d.charges;
  const plans = useQuery({ queryKey: ["plans"], queryFn: () => api<Plan[]>("/plans") });
  const [planId, setPlanId] = useState<string>(c.plan?.id ?? "none");
  const [custom, setCustom] = useState(c.price_override_paise !== null ? paiseToInput(c.price_override_paise) : "");
  const [kind, setKind] = useState<"none" | "percent" | "amount">(c.discount?.kind ?? "none");
  const [value, setValue] = useState(c.discount ? (c.discount.kind === "percent" ? String(c.discount.value) : paiseToInput(c.discount.value)) : "");
  const [months, setMonths] = useState<number>(0);
  const [label, setLabel] = useState(c.discount?.label ?? "");
  const [note, setNote] = useState(c.note ?? "");
  const [reason, setReason] = useState("");
  const { save, saving, error } = useSave(d.tenant.id, onClose, "Charges updated");
  const offered = (plans.data ?? []).filter((p) => p.active || p.id === c.plan?.id);

  const submit = () => save(() => {
    const r = needReason(reason);
    const price = custom.trim() ? parseRupees(custom) : null;
    if (custom.trim() && price === null) throw new Error("Custom price must be in rupees, e.g. 799.");
    let discount = null;
    if (kind !== "none") {
      const v = kind === "percent" ? Number(value) : parseRupees(value);
      if (!v || (kind === "percent" && (!Number.isInteger(v) || v > 100))) throw new Error(kind === "percent" ? "Discount must be 1-100%." : "Enter the discount in rupees.");
      discount = { kind, value: v, label: label.trim(), until: months ? inDays(months * 30) : null };
    }
    const keepDiscount = kind !== "none" && c.discount && months === 0 && c.discount.kind === kind &&
      discount?.value === c.discount.value && label.trim() === c.discount.label;
    return api(`/platform/tenants/${d.tenant.id}/billing`, {
      method: "PUT",
      body: { reason: r, plan_id: planId === "none" ? null : planId, price_override_paise: price, note: note.trim(),
              ...(keepDiscount ? {} : { discount }) },
    });
  });

  return (
    <Sheet visible title="Plan, price & discount" onClose={onClose} testID="price-sheet"
      footer={<Button testID="price-save-button" label="Save" loading={saving} onPress={submit} />}>
      <Chips label="Plan" testIDPrefix="price-plan" value={planId} onChange={setPlanId}
        options={[{ value: "none", label: "No plan" }, ...offered.map((p) => ({ value: p.id, label: `${p.name} · ${formatPaise(p.monthly_paise)}` }))]} />
      <Field label="Custom monthly price (₹, optional)" value={custom} onChangeText={setCustom} placeholder="Plan price" keyboardType="decimal-pad"
        testID="price-custom-input" hint="Leave empty to use the plan's price." />
      <Chips label="Discount" testIDPrefix="price-discount" value={kind} onChange={setKind}
        options={[{ value: "none", label: "None" }, { value: "percent", label: "Percent off" }, { value: "amount", label: "₹ off each month" }]} />
      {kind !== "none" ? <>
        <Field label={kind === "percent" ? "Percent off" : "₹ off each month"} value={value} onChangeText={setValue}
          placeholder={kind === "percent" ? "20" : "200"} keyboardType="decimal-pad" testID="price-discount-value" />
        <Field label="Shown as" value={label} onChangeText={setLabel} placeholder="Launch offer" testID="price-discount-label" />
        <Chips label="For" testIDPrefix="price-discount-months" value={months} onChange={setMonths}
          options={[{ value: 0, label: c.discount?.until ? "Keep end date" : "Until removed" }, { value: 1, label: "1 month" },
                    { value: 3, label: "3 months" }, { value: 6, label: "6 months" }, { value: 12, label: "12 months" }]} />
      </> : null}
      <Field label="Billing note (only you see it)" value={note} onChangeText={setNote} placeholder="Pays by UPI on the 5th" testID="price-note-input" />
      <ReasonField value={reason} onChange={setReason} />
      <ErrorBox message={error} testID="price-error" />
    </Sheet>
  );
}

function ChargeSheet({ tenantId, onClose }: { tenantId: string; onClose: () => void }) {
  const [name, setName] = useState("");
  const [amount, setAmount] = useState("");
  const [kind, setKind] = useState<"monthly" | "one_time">("one_time");
  const [reason, setReason] = useState("");
  const { save, saving, error } = useSave(tenantId, onClose, "Charge added");
  return (
    <Sheet visible title="Add a charge" onClose={onClose} testID="charge-sheet"
      footer={<Button testID="charge-save-button" label="Add charge" loading={saving} onPress={() => save(() => {
        const paise = parseRupees(amount);
        if (!paise) throw new Error("Enter the amount in rupees.");
        return api(`/platform/tenants/${tenantId}/charges`, { method: "POST", body: { name: name.trim(), amount_paise: paise, kind, reason: needReason(reason) } });
      })} />}>
      <Chips label="Type" testIDPrefix="charge-kind" value={kind} onChange={setKind}
        options={[{ value: "one_time", label: "One-time" }, { value: "monthly", label: "Every month" }]} />
      <Field label="What for" value={name} onChangeText={setName} placeholder={kind === "monthly" ? "Extra outlet" : "Setup and menu entry"} testID="charge-name-input" />
      <Field label="Amount (₹)" value={amount} onChangeText={setAmount} placeholder="1500" keyboardType="decimal-pad" testID="charge-amount-input" />
      <ReasonField value={reason} onChange={setReason} />
      <ErrorBox message={error} testID="charge-error" />
    </Sheet>
  );
}

function ChargeRow({ tenantId, charge }: { tenantId: string; charge: Charge }) {
  const styles = useStyles();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const { save, saving, error } = useSave(tenantId, () => setOpen(false), "Charge removed");
  return (
    <View style={styles.chargeRow}>
      <Text style={styles.lineLabel}>{charge.name} · {charge.kind === "monthly" ? "monthly" : "one-time"} · {formatPaise(charge.amount_paise)}</Text>
      <SmallButton testID={`charge-remove-${charge.name}`} icon="close" label="Remove" tone="danger" onPress={() => setOpen(true)} />
      {open ? (
        <Sheet visible title={`Remove ${charge.name}?`} onClose={() => setOpen(false)} testID="charge-remove-sheet"
          footer={<Button testID="charge-remove-confirm" label="Remove charge" variant="danger" loading={saving}
            onPress={() => save(() => api(`/platform/tenants/${tenantId}/charges/${charge.id}?reason=${encodeURIComponent(needReason(reason))}`, { method: "DELETE" }))} />}>
          <ReasonField value={reason} onChange={setReason} />
          <ErrorBox message={error} />
        </Sheet>
      ) : null}
    </View>
  );
}

function EditSheet({ d, onClose }: { d: TenantDetail; onClose: () => void }) {
  const [name, setName] = useState(d.tenant.name);
  const [city, setCity] = useState(d.city ?? "");
  const [mode, setMode] = useState<Tenant["payment_mode"]>(d.tenant.payment_mode);
  const [reason, setReason] = useState("");
  const { save, saving, error } = useSave(d.tenant.id, onClose, "Details saved");
  const styles = useStyles();
  return (
    <Sheet visible title="Edit details" onClose={onClose} testID="edit-sheet"
      footer={<Button testID="edit-save-button" label="Save" loading={saving} onPress={() => save(() => api(`/platform/tenants/${d.tenant.id}`, {
        method: "PATCH", body: { name: name.trim(), ...(city.trim() ? { city: city.trim() } : {}), payment_mode: mode, reason: needReason(reason) },
      }))} />}>
      <Field label="Restaurant name" value={name} onChangeText={setName} testID="edit-name-input" />
      <Field label="City" value={city} onChangeText={setCity} testID="edit-city-input" />
      <Chips label="Customer payments" testIDPrefix="edit-mode" value={mode} onChange={setMode}
        options={(Object.keys(MODE) as Tenant["payment_mode"][]).map((m) => ({ value: m, label: MODE[m] }))} />
      <Text style={styles.muted}>{`The restaurant code /${d.tenant.slug} can't change: it's printed in every table QR.`}</Text>
      <ReasonField value={reason} onChange={setReason} />
      <ErrorBox message={error} testID="edit-error" />
    </Sheet>
  );
}

function SuspendConfirm({ tenant, onClose }: { tenant: Tenant; onClose: () => void }) {
  const { save, saving } = useSave(tenant.id, onClose, tenant.suspended ? "Restaurant reactivated" : "Restaurant suspended");
  return (
    <Confirm visible testID="suspend-confirm" title={tenant.suspended ? `Reactivate ${tenant.name}?` : `Suspend ${tenant.name}?`}
      message={tenant.suspended ? "Staff can sign in and customers can order again." : "Staff are signed out and can't sign in, and customers can't order, until you reactivate it."}
      confirmLabel={tenant.suspended ? "Reactivate" : "Suspend"} loading={saving} onClose={onClose}
      onConfirm={() => save(() => api(`/tenants/${tenant.id}/${tenant.suspended ? "reactivate" : "suspend"}`, { method: "POST" }))} />
  );
}

const useStyles = makeStyles((c) => ({
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.sm, marginBottom: spacing.lg },
  cardTitle: { fontSize: fontSize.sm, color: c.muted, fontWeight: "800", textTransform: "uppercase" },
  big: { fontSize: fontSize.xl, fontWeight: "800" },
  muted: { fontSize: fontSize.base, color: c.muted },
  freeNote: { fontSize: fontSize.base, color: c.success, fontWeight: "700" },
  note: { fontSize: fontSize.base, color: c.onSurface, fontStyle: "italic" },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm, marginTop: spacing.xs },
  line: { flexDirection: "row", justifyContent: "space-between", gap: spacing.md },
  lineLabel: { flex: 1, fontSize: fontSize.base, color: c.onSurface },
  lineAmt: { fontSize: fontSize.base, color: c.onSurface, fontWeight: "600" },
  total: { borderTopWidth: 1, borderTopColor: c.divider, paddingTop: spacing.sm },
  totalLabel: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  totalAmt: { fontSize: fontSize.lg, fontWeight: "800", color: c.brandPrimary },
  chargeRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  user: { fontSize: fontSize.base, color: c.onSurface },
  flex1: { flex: 1 },
  hist: { gap: 2, paddingVertical: spacing.xs, borderBottomWidth: 1, borderBottomColor: c.divider },
  histTitle: { fontSize: fontSize.base, color: c.onSurface, fontWeight: "600" },
}));
