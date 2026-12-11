import { Image } from "expo-image";
import { ReactNode } from "react";
import { Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { fileUrl } from "@/src/api";
import { Icon } from "@/src/components/icon";
import type { PublicMenu } from "@/src/orders";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

// Customer web pages (no login): brand header and the one generic error screen.
export function CustomerHeader({ menu, right }: { menu: Pick<PublicMenu, "restaurant" | "table">; right?: ReactNode }) {
  const styles = useStyles();
  const insets = useSafeAreaInsets();
  const { colors } = useTheme();
  const variant = menu.restaurant.theme?.layout.header ?? "standard"; // theme layout variant
  const banner = variant === "banner";
  return (
    <View style={[styles.header, banner && styles.banner, variant === "centered" && styles.centered, { paddingTop: insets.top + spacing.md }]}
      testID={`customer-header-${variant}`}>
      {menu.restaurant.logo_url ? (
        <Image source={{ uri: fileUrl(menu.restaurant.logo_url)! }} style={styles.logo} contentFit="cover" testID="customer-logo" />
      ) : (
        <View style={[styles.logo, { backgroundColor: colors.brandPrimary }]} />
      )}
      <View style={styles.flex}>
        <Text style={[styles.name, banner && styles.onBanner, variant === "centered" && styles.center]} numberOfLines={1} testID="customer-restaurant-name">{menu.restaurant.name}</Text>
        <Text style={[styles.table, banner && styles.onBanner, variant === "centered" && styles.center]} testID="customer-table-label">
          Table {menu.table.number}{menu.table.name ? ` · ${menu.table.name}` : ""}
        </Text>
      </View>
      {right}
    </View>
  );
}

export function CustomerError({ message }: { message: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.error} testID="customer-error">
      <View style={styles.errorIcon}><Icon name="qrcode-remove" size={40} color={colors.error} /></View>
      <Text style={styles.errorTitle}>We can&apos;t open this table</Text>
      <Text style={styles.errorText} testID="customer-error-message">{message}</Text>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  header: { flexDirection: "row", alignItems: "center", gap: spacing.md, paddingHorizontal: spacing.lg, paddingBottom: spacing.md, backgroundColor: c.surfaceSecondary, borderBottomWidth: 1, borderBottomColor: c.border },
  logo: { width: 44, height: 44, borderRadius: radius.md },
  flex: { flex: 1 },
  banner: { backgroundColor: c.brandPrimary, paddingBottom: spacing.xl, borderBottomWidth: 0 },
  centered: { flexWrap: "wrap", justifyContent: "center" },
  onBanner: { color: c.onBrandPrimary },
  center: { textAlign: "center" },
  name: { fontSize: fontSize.xl, fontWeight: "800", color: c.onSurface },
  table: { fontSize: fontSize.base, fontWeight: "700", color: c.brandPrimary, marginTop: 2 },
  error: { flex: 1, alignItems: "center", justifyContent: "center", padding: spacing["2xl"], gap: spacing.md, backgroundColor: c.surface },
  errorIcon: { width: 80, height: 80, borderRadius: radius.lg, backgroundColor: c.surfaceTertiary, alignItems: "center", justifyContent: "center" },
  errorTitle: { fontSize: fontSize.xl, fontWeight: "800", color: c.onSurface, textAlign: "center" },
  errorText: { fontSize: fontSize.lg, color: c.onSurfaceTertiary, textAlign: "center", maxWidth: 360, lineHeight: 22 },
}));
