import { Image } from "expo-image";
import { usePathname, useRouter } from "expo-router";
import { useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { fileUrl, ROLE_LABEL } from "@/src/api";
import { useAuth } from "@/src/auth";
import { Icon } from "@/src/components/icon";
import { NAV_ITEMS } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

export function Sidebar() {
  const { user, logout } = useAuth();
  const [collapsed, setCollapsed] = useState(false);
  const pathname = usePathname();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const styles = useStyles();
  const { colors } = useTheme();
  if (!user) return null;

  const accent = user.tenant_primary_color ?? colors.brandPrimary;
  const items = NAV_ITEMS.filter((i) => i.roles.includes(user.role));
  const brandName = user.tenant_name ?? "Restaurant Ecosystem";

  return (
    <View
      testID="sidebar"
      style={[styles.root, { width: collapsed ? 76 : 260, paddingTop: insets.top + spacing.lg, paddingBottom: insets.bottom + spacing.lg }]}
    >
      <View style={styles.brandRow}>
        {user.tenant_logo_url ? (
          <Image source={{ uri: fileUrl(user.tenant_logo_url) ?? undefined }} style={styles.logo} contentFit="cover" />
        ) : (
          <View testID="sidebar-tenant-logo" style={[styles.logo, { backgroundColor: accent }]}>
            <Text style={styles.logoText}>{brandName.charAt(0)}</Text>
          </View>
        )}
        {!collapsed ? (
          <View style={styles.flex}>
            <Text style={styles.brandName} numberOfLines={1} testID="sidebar-tenant-name">
              {brandName}
            </Text>
            <Text style={styles.brandSub} numberOfLines={1}>
              {user.tenant_slug ?? "Platform"}
            </Text>
          </View>
        ) : null}
      </View>

      <ScrollView style={styles.flex} contentContainerStyle={styles.nav}>
        {items.map((item) => {
          const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
          return (
            <Pressable
              key={item.key}
              testID={`sidebar-nav-${item.key}`}
              onPress={() => router.navigate(item.href as never)}
              style={({ pressed, hovered }: { pressed: boolean; hovered?: boolean }) => [
                styles.navItem,
                active && { backgroundColor: colors.brandTertiary },
                !active && (pressed || hovered) && { backgroundColor: colors.surfaceTertiary },
                collapsed && styles.navItemCollapsed,
              ]}
            >
              {active ? <View style={[styles.activeBar, { backgroundColor: accent }]} /> : null}
              <Icon name={item.icon} size={22} color={active ? accent : colors.onSurfaceTertiary} />
              {!collapsed ? (
                <Text style={[styles.navLabel, active && { color: accent, fontWeight: "700" }]}>{item.label}</Text>
              ) : null}
            </Pressable>
          );
        })}
      </ScrollView>

      <View style={styles.footer}>
        {!collapsed ? (
          <View style={styles.userBox}>
            <Text style={styles.userName} numberOfLines={1} testID="sidebar-user-name">
              {user.name}
            </Text>
            <Text style={styles.userRole} numberOfLines={1}>
              {ROLE_LABEL[user.role]} · {user.email}
            </Text>
          </View>
        ) : null}
        <Pressable
          testID="sidebar-logout-button"
          onPress={() => void logout()}
          style={[styles.navItem, collapsed && styles.navItemCollapsed]}
        >
          <Icon name="logout" size={22} color={colors.error} />
          {!collapsed ? <Text style={[styles.navLabel, { color: colors.error }]}>Log out</Text> : null}
        </Pressable>
        <Pressable
          testID="sidebar-collapse-toggle"
          onPress={() => setCollapsed((v) => !v)}
          style={[styles.navItem, collapsed && styles.navItemCollapsed]}
        >
          <Icon name={collapsed ? "chevron-double-right" : "chevron-double-left"} size={22} color={colors.muted} />
          {!collapsed ? <Text style={[styles.navLabel, { color: colors.muted }]}>Collapse</Text> : null}
        </Pressable>
      </View>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: {
    backgroundColor: c.surfaceSecondary,
    borderRightWidth: 1,
    borderRightColor: c.border,
    paddingHorizontal: spacing.md,
  },
  flex: { flex: 1 },
  brandRow: { flexDirection: "row", alignItems: "center", gap: spacing.md, paddingHorizontal: spacing.xs, marginBottom: spacing.xl },
  logo: { width: 44, height: 44, borderRadius: radius.md, alignItems: "center", justifyContent: "center", overflow: "hidden" },
  logoText: { color: c.onBrandPrimary, fontSize: fontSize.xl, fontWeight: "800" },
  brandName: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  brandSub: { fontSize: fontSize.sm, color: c.muted },
  nav: { gap: spacing.xs },
  navItem: {
    minHeight: 44,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingHorizontal: spacing.md,
    borderRadius: radius.md,
    overflow: "hidden",
  },
  navItemCollapsed: { justifyContent: "center", paddingHorizontal: 0 },
  activeBar: { position: "absolute", left: 0, top: 10, bottom: 10, width: 3, borderRadius: 2 },
  navLabel: { fontSize: fontSize.base, color: c.onSurfaceSecondary, fontWeight: "500" },
  footer: { borderTopWidth: 1, borderTopColor: c.border, paddingTop: spacing.md, gap: spacing.xs },
  userBox: { paddingHorizontal: spacing.md, paddingBottom: spacing.sm },
  userName: { fontSize: fontSize.base, fontWeight: "700", color: c.onSurface },
  userRole: { fontSize: fontSize.sm, color: c.muted },
}));
