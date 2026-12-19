import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Pressable, Text, View } from "react-native";

import { api, formatPaise, paiseToInput, parseRupees, Plan } from "@/src/api";
import { useAuth } from "@/src/auth";
import { ErrorBox, Field, Sheet, SwitchRow } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button, EmptyState, Skeleton } from "@/src/components/ui";
import { canSee } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";
import { toastOk } from "@/src/toast";

const limitText = (n: number | null, what: string) => (n === null ? `Unlimited ${what}` : `${n} ${what}`);

// S3a: the platform admin's price plans (fixed monthly price + limits). Plans are archived, never deleted.
export default function Plans() {
  const { user } = useAuth();
  const styles = useStyles();
  const { colors } = useTheme();
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const q = useQuery({ queryKey: ["plans"], queryFn: () => api<Plan[]>("/plans"), enabled: canSee(user?.role, "plans") });

  return (
    <ScreenShell testID="plans-screen" title="Plans & pricing" subtitle="Fixed monthly plans for restaurants" navKey="plans"
      refreshing={q.isRefetching} onRefresh={() => void q.refetch()}
      action={<Button testID="plans-add-button" label="New plan" icon="plus" onPress={() => setEditing("new")} />}>
      {q.isLoading ? (
        <Skeleton style={{ height: 120 }} />
      ) : q.isError ? (
        <EmptyState testID="plans-error" icon="alert-circle-outline" title="Couldn't load plans" message={(q.error as Error).message} />
      ) : !q.data?.length ? (
        <EmptyState testID="plans-empty" icon="tag-outline" title="No plans yet"
          message="Create your first plan, for example Basic at ₹999 a month with up to 15 tables." />
      ) : (
        <View style={styles.list}>
          {q.data.map((p) => (
            <Pressable key={p.id} testID={`plan-card-${p.name}`} onPress={() => setEditing(p)} style={[styles.card, !p.active && styles.archived]}>
              <View style={styles.row}>
                <Text style={styles.name}>{p.name}</Text>
                {!p.active ? <Text style={[styles.badge, { color: colors.muted }]}>Archived</Text> : null}
                <Text style={styles.price}>{formatPaise(p.monthly_paise)}<Text style={styles.per}> / month</Text></Text>
              </View>
              {p.description ? <Text style={styles.desc}>{p.description}</Text> : null}
              <Text style={styles.meta}>
                {[limitText(p.limits.tables, "tables"), limitText(p.limits.staff, "staff"), limitText(p.limits.counters, "counters")].join(" · ")}
                {p.yearly_paise !== null ? ` · ${formatPaise(p.yearly_paise)} / year` : ""}
              </Text>
              <Text style={styles.meta}>{p.restaurants} {p.restaurants === 1 ? "restaurant" : "restaurants"} on this plan</Text>
            </Pressable>
          ))}
        </View>
      )}
      {editing ? <PlanSheet plan={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
    </ScreenShell>
  );
}

function PlanSheet({ plan, onClose }: { plan: Plan | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(plan?.name ?? "");
  const [description, setDescription] = useState(plan?.description ?? "");
  const [monthly, setMonthly] = useState(plan ? paiseToInput(plan.monthly_paise) : "");
  const [yearly, setYearly] = useState(plan?.yearly_paise != null ? paiseToInput(plan.yearly_paise) : "");
  const [limits, setLimits] = useState({
    tables: plan?.limits.tables?.toString() ?? "", staff: plan?.limits.staff?.toString() ?? "", counters: plan?.limits.counters?.toString() ?? "",
  });
  const [active, setActive] = useState(plan?.active ?? true);
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => {
      const m = parseRupees(monthly);
      const y = yearly.trim() ? parseRupees(yearly) : null;
      if (name.trim().length < 2) throw new Error("Enter a plan name.");
      if (m === null) throw new Error("Enter the monthly price in rupees, e.g. 999.");
      if (yearly.trim() && y === null) throw new Error("Enter the yearly price in rupees, or leave it empty.");
      const lim = Object.fromEntries(Object.entries(limits).map(([k, v]) => {
        if (!v.trim()) return [k, null];
        const n = Number(v);
        if (!Number.isInteger(n) || n < 1) throw new Error(`Limit for ${k} must be a whole number, or empty for unlimited.`);
        return [k, n];
      }));
      const body = { name: name.trim(), description: description.trim(), monthly_paise: m, yearly_paise: y, limits: lim };
      return plan
        ? api<Plan>(`/plans/${plan.id}`, { method: "PATCH", body: { ...body, active } })
        : api<Plan>("/plans", { method: "POST", body });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["plans"] });
      toastOk(plan ? "Plan saved. New prices apply from each restaurant's next bill." : "Plan created");
      onClose();
    },
    onError: (e) => setError((e as Error).message),
  });

  return (
    <Sheet visible title={plan ? `Edit ${plan.name}` : "New plan"} onClose={onClose} testID="plan-sheet"
      footer={<Button testID="plan-save-button" label={plan ? "Save plan" : "Create plan"} onPress={() => save.mutate()} loading={save.isPending} />}>
      <Field label="Plan name" value={name} onChangeText={setName} placeholder="Basic" testID="plan-name-input" />
      <Field label="Description" value={description} onChangeText={setDescription} placeholder="For small cafes" testID="plan-desc-input" />
      <Field label="Monthly price (₹)" value={monthly} onChangeText={setMonthly} placeholder="999" keyboardType="decimal-pad" testID="plan-monthly-input"
        hint="GST is added on the invoice." />
      <Field label="Yearly price (₹, optional)" value={yearly} onChangeText={setYearly} placeholder="9990" keyboardType="decimal-pad"
        testID="plan-yearly-input" hint="For example 10 months' price for 12 months." />
      <Field label="Max tables" value={limits.tables} onChangeText={(v) => setLimits({ ...limits, tables: v })} placeholder="Unlimited"
        keyboardType="number-pad" testID="plan-limit-tables" />
      <Field label="Max staff accounts" value={limits.staff} onChangeText={(v) => setLimits({ ...limits, staff: v })} placeholder="Unlimited"
        keyboardType="number-pad" testID="plan-limit-staff" />
      <Field label="Max counters" value={limits.counters} onChangeText={(v) => setLimits({ ...limits, counters: v })} placeholder="Unlimited"
        keyboardType="number-pad" testID="plan-limit-counters" />
      {plan ? <SwitchRow label="Offered to new restaurants" value={active} onChange={setActive} testID="plan-active-switch" /> : null}
      <ErrorBox message={error} testID="plan-error" />
    </Sheet>
  );
}

const useStyles = makeStyles((c) => ({
  list: { gap: spacing.md },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.xs },
  archived: { opacity: 0.6 },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  name: { flex: 1, fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  badge: { fontSize: fontSize.sm, fontWeight: "700" },
  price: { fontSize: fontSize.lg, fontWeight: "800", color: c.brandPrimary },
  per: { fontSize: fontSize.sm, color: c.muted, fontWeight: "400" },
  desc: { fontSize: fontSize.base, color: c.onSurface },
  meta: { fontSize: fontSize.sm, color: c.muted },
}));
