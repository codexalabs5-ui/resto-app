import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { Pressable, Text, View } from "react-native";

import { Access, api } from "@/src/api";
import { useAuth } from "@/src/auth";
import { Icon } from "@/src/components/icon";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

type Step = { key: string; label: string; done: boolean; optional: boolean };
type Onboarding = { access: Access; steps: Step[]; complete: boolean };

// Where each step is done in the app.
const HREF: Record<string, string> = {
  verify_email: "/verify-email", menu: "/menu", tables: "/tables", test_order: "/tables", staff: "/users", branding: "/branding",
};

// S1: setup checklist for a new restaurant (owner/admin). Hidden once every required step is done.
export function SetupChecklist() {
  const { user } = useAuth();
  const router = useRouter();
  const styles = useStyles();
  const { colors } = useTheme();
  const enabled = user?.role === "owner" || user?.role === "admin";
  const q = useQuery({ queryKey: ["onboarding"], queryFn: () => api<Onboarding>("/onboarding"), enabled });
  if (!enabled || !q.data || q.data.complete) return null;
  const done = q.data.steps.filter((s) => s.done).length;

  return (
    <View style={styles.card} testID="setup-checklist">
      <Text style={styles.title}>Set up your restaurant</Text>
      <Text style={styles.sub}>{done} of {q.data.steps.length} done</Text>
      {q.data.steps.map((s) => (
        <Pressable key={s.key} testID={`setup-step-${s.key}`} style={styles.row} disabled={s.done}
          onPress={() => router.push(HREF[s.key] as never)}>
          <Icon name={s.done ? "check-circle" : "circle-outline"} size={22} color={s.done ? colors.success : colors.muted} />
          <Text style={[styles.label, s.done && styles.doneLabel]}>
            {s.label}{s.optional ? <Text style={styles.optional}>  (optional)</Text> : null}
          </Text>
          {!s.done ? <Icon name="chevron-right" size={20} color={colors.muted} /> : null}
        </Pressable>
      ))}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.sm, marginBottom: spacing.lg },
  title: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  sub: { fontSize: fontSize.sm, color: c.muted, marginTop: -spacing.xs },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.md, minHeight: 44 },
  label: { flex: 1, fontSize: fontSize.base, color: c.onSurface, fontWeight: "600" },
  doneLabel: { color: c.muted, textDecorationLine: "line-through", fontWeight: "400" },
  optional: { color: c.muted, fontWeight: "400" },
}));
