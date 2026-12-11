import { useRouter } from "expo-router";
import { Pressable, Text, View } from "react-native";

import { useAuth } from "@/src/auth";
import { Icon } from "@/src/components/icon";
import { ScreenShell } from "@/src/components/screen-shell";
import { NAV_ITEMS, TAB_KEYS } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

// Phone-only overflow for sections that don't fit in the 4 bottom tabs.
export default function More() {
  const { user, logout } = useAuth();
  const router = useRouter();
  const styles = useStyles();
  const { colors } = useTheme();
  const items = NAV_ITEMS.filter((i) => user && i.roles.includes(user.role) && !TAB_KEYS.includes(i.key));

  return (
    <ScreenShell testID="more-screen" title="More" subtitle={user?.tenant_name ?? "Platform"} inTabs>
      <View style={styles.list}>
        {items.map((item, idx) => (
          <Pressable
            key={item.key}
            testID={`more-nav-${item.key}`}
            onPress={() => router.push(item.href as never)}
            style={({ pressed }) => [styles.row, idx > 0 && styles.divider, pressed && { backgroundColor: colors.surfaceTertiary }]}
          >
            <View style={styles.iconBox}>
              <Icon name={item.icon} size={22} color={colors.brandPrimary} />
            </View>
            <Text style={styles.label}>{item.label}</Text>
            <Icon name="chevron-right" size={22} color={colors.muted} />
          </Pressable>
        ))}
      </View>
      <Pressable testID="more-logout-button" onPress={() => void logout()} style={[styles.list, styles.row]}>
        <View style={styles.iconBox}>
          <Icon name="logout" size={22} color={colors.error} />
        </View>
        <Text style={[styles.label, { color: colors.error }]}>Log out</Text>
      </Pressable>
    </ScreenShell>
  );
}

const useStyles = makeStyles((c) => ({
  list: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, overflow: "hidden" },
  row: { minHeight: 56, flexDirection: "row", alignItems: "center", gap: spacing.md, paddingHorizontal: spacing.lg },
  divider: { borderTopWidth: 1, borderTopColor: c.divider },
  iconBox: { width: 36, height: 36, borderRadius: radius.sm, backgroundColor: c.brandTertiary, alignItems: "center", justifyContent: "center" },
  label: { flex: 1, fontSize: fontSize.lg, color: c.onSurface, fontWeight: "600" },
}));
