import { useQuery } from "@tanstack/react-query";
import { Text, useWindowDimensions, View } from "react-native";

import { api, Tenant } from "@/src/api";
import { useAuth } from "@/src/auth";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button, EmptyState, Skeleton } from "@/src/components/ui";
import { canSee, WIDE_BREAKPOINT } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

const MODE_LABEL: Record<Tenant["payment_mode"], string> = {
  BOTH: "UPI + Pay later",
  UPI_ONLY: "UPI only",
  PAY_LATER_ONLY: "Pay later only",
};

export default function Tenants() {
  const { user } = useAuth();
  const { width } = useWindowDimensions();
  const styles = useStyles();
  const { colors } = useTheme();
  const cols = width >= WIDE_BREAKPOINT ? 2 : 1;
  const q = useQuery({
    queryKey: ["tenants"],
    queryFn: () => api<Tenant[]>("/tenants"),
    enabled: canSee(user?.role, "tenants"),
  });
  const cardWidth = cols === 2 ? "48.5%" : "100%";

  return (
    <ScreenShell
      testID="tenants-screen"
      title="Restaurants"
      subtitle="All tenants on the platform"
      navKey="tenants"
      refreshing={q.isRefetching}
      onRefresh={() => void q.refetch()}
    >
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
        <EmptyState testID="tenants-empty-state" icon="store-outline" title="No restaurants yet" message="Onboard a tenant to get started." />
      ) : (
        <View style={styles.grid} testID="tenants-grid">
          {q.data.map((t) => (
            <View key={t.id} style={[styles.card, { width: cardWidth }]} testID={`tenant-card-${t.slug}`}>
              <View style={[styles.logo, { backgroundColor: t.primary_color }]}>
                <Text style={styles.logoText}>{t.name.charAt(0)}</Text>
              </View>
              <View style={styles.flex}>
                <Text style={styles.name} numberOfLines={1}>
                  {t.name}
                </Text>
                <Text style={styles.slug}>/{t.slug}</Text>
                <View style={styles.tags}>
                  <View style={styles.tag}>
                    <Text style={styles.tagText}>{MODE_LABEL[t.payment_mode]}</Text>
                  </View>
                  <View style={[styles.tag, { backgroundColor: t.suspended ? colors.error : colors.success }]}>
                    <Text style={[styles.tagText, { color: colors.onSuccess }]}>{t.suspended ? "Suspended" : "Active"}</Text>
                  </View>
                </View>
              </View>
            </View>
          ))}
        </View>
      )}
    </ScreenShell>
  );
}

const useStyles = makeStyles((c) => ({
  grid: { flexDirection: "row", flexWrap: "wrap", gap: spacing.lg },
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
