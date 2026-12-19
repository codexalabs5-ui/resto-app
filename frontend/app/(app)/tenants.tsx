import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { useState } from "react";
import { Pressable, Text, TextInput, useWindowDimensions, View } from "react-native";

import { api, formatPaise, Tenant, TenantRow } from "@/src/api";
import { useAuth } from "@/src/auth";
import { accessLabel } from "@/src/access";
import { Chips } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button, EmptyState, Skeleton } from "@/src/components/ui";
import { canSee, WIDE_BREAKPOINT } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

const MODE_LABEL: Record<Tenant["payment_mode"], string> = {
  BOTH: "UPI + Pay later",
  UPI_ONLY: "UPI only",
  PAY_LATER_ONLY: "Pay later only",
};

type Filter = "all" | "trial" | "paid" | "comp" | "not_live" | "suspended";
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" }, { value: "trial", label: "On trial" }, { value: "paid", label: "Paying" },
  { value: "comp", label: "Free" }, { value: "not_live", label: "Not live" }, { value: "suspended", label: "Suspended" },
];

export default function Tenants() {
  const { user } = useAuth();
  const { width } = useWindowDimensions();
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const cols = width >= WIDE_BREAKPOINT ? 2 : 1;
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const q = useQuery({
    queryKey: ["tenants", filter, search.trim()],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (filter !== "all") qs.set("status", filter);
      if (search.trim()) qs.set("q", search.trim());
      return api<TenantRow[]>(`/platform/tenants${qs.toString() ? `?${qs}` : ""}`);
    },
    enabled: canSee(user?.role, "tenants"),
  });
  const toneColor = { ok: colors.success, warn: colors.warning, bad: colors.error };
  const cardWidth = cols === 2 ? "48.5%" : "100%";

  return (
    <ScreenShell
      testID="tenants-screen"
      title="Restaurants"
      subtitle="All tenants on the platform"
      navKey="tenants"
      refreshing={q.isRefetching}
      onRefresh={() => void q.refetch()}
      toolbar={<Chips testIDPrefix="tenants-filter" value={filter} onChange={setFilter} options={FILTERS} />}
    >
      <TextInput testID="tenants-search-input" value={search} onChangeText={setSearch} placeholder="Search name, code or city"
        placeholderTextColor={colors.muted} style={styles.search} autoCapitalize="none" autoCorrect={false} />
      {q.isLoading ? (
        <View style={styles.grid}>
          {[0, 1].map((i) => (
            <Skeleton key={i} style={{ height: 120, width: cardWidth }} />
          ))}
        </View>
      ) : q.isError ? (
        <EmptyState
          testID="tenants-error-state"
          icon="alert-circle-outline"
          title="Couldn't load restaurants"
          message={(q.error as Error).message}
          action={<Button testID="tenants-retry-button" label="Retry" onPress={() => void q.refetch()} />}
        />
      ) : !q.data?.length ? (
        <EmptyState testID="tenants-empty-state" icon="store-outline" title="No restaurants here"
          message={filter === "all" && !search ? "Restaurants appear here when they sign up." : "Nothing matches this filter."} />
      ) : (
        <View style={styles.grid} testID="tenants-grid">
          {q.data.map((t) => {
            const tag = accessLabel(t);
            return (
              <Pressable key={t.id} style={[styles.card, { width: cardWidth }]} testID={`tenant-card-${t.slug}`}
                onPress={() => router.push({ pathname: "/restaurant/[id]", params: { id: t.id } })}>
                <View style={[styles.logo, { backgroundColor: t.primary_color }]}>
                  <Text style={styles.logoText}>{t.name.charAt(0)}</Text>
                </View>
                <View style={styles.flex}>
                  <Text style={styles.name} numberOfLines={1}>{t.name}</Text>
                  <Text style={styles.slug} numberOfLines={1}>/{t.slug}{t.city ? ` · ${t.city}` : ""}{t.owner_name ? ` · ${t.owner_name}` : ""}</Text>
                  <View style={styles.tags}>
                    <View style={[styles.tag, { backgroundColor: toneColor[tag.tone] }]}>
                      <Text style={[styles.tagText, { color: tag.tone === "warn" ? colors.onWarning : colors.onSuccess }]}>{tag.text}</Text>
                    </View>
                    <View style={styles.tag}>
                      <Text style={styles.tagText}>{t.plan_name ?? "No plan"} · {formatPaise(t.monthly_total_paise)}/mo</Text>
                    </View>
                    <View style={styles.tag}><Text style={styles.tagText}>{MODE_LABEL[t.payment_mode]}</Text></View>
                  </View>
                </View>
              </Pressable>
            );
          })}
        </View>
      )}
    </ScreenShell>
  );
}

const useStyles = makeStyles((c) => ({
  grid: { flexDirection: "row", flexWrap: "wrap", gap: spacing.lg },
  search: {
    minHeight: 44, borderWidth: 1, borderColor: c.border, borderRadius: radius.md, paddingHorizontal: spacing.md,
    backgroundColor: c.surfaceSecondary, color: c.onSurface, fontSize: fontSize.base, marginBottom: spacing.lg,
  },
  card: {
    flexDirection: "row",
    gap: spacing.lg,
    backgroundColor: c.surfaceSecondary,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: c.border,
    padding: spacing.lg,
  },
  logo: { width: 56, height: 56, borderRadius: radius.md, alignItems: "center", justifyContent: "center" },
  logoText: { color: c.onBrandPrimary, fontSize: fontSize["2xl"], fontWeight: "800" },
  flex: { flex: 1, gap: spacing.xs },
  name: { fontSize: fontSize.lg, fontWeight: "700", color: c.onSurface },
  slug: { fontSize: fontSize.sm, color: c.muted },
  tags: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm, marginTop: spacing.xs },
  tag: { backgroundColor: c.brandTertiary, borderRadius: radius.pill, paddingHorizontal: spacing.md, paddingVertical: spacing.xs },
  tagText: { fontSize: fontSize.sm, color: c.onBrandTertiary, fontWeight: "700" },
}));
