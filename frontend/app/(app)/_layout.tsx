import { Redirect, Stack, usePathname } from "expo-router";
import { ActivityIndicator, StyleSheet, useWindowDimensions, View } from "react-native";

import { useAuth } from "@/src/auth";
import { Sidebar } from "@/src/components/sidebar";
import { WIDE_BREAKPOINT } from "@/src/navigation";
import { useTheme } from "@/src/theme";

// Dashboard shell: auth gate + sidebar on tablet/web; phone uses (tabs) below.
export default function AppLayout() {
  const { status, user } = useAuth();
  const path = usePathname();
  const { width } = useWindowDimensions();
  const { colors } = useTheme();

  if (status === "loading") {
    return (
      <View style={[styles.center, { backgroundColor: colors.surface }]}>
        <ActivityIndicator color={colors.brandPrimary} />
      </View>
    );
  }
  if (status === "signedOut") return <Redirect href="/login" />;
  // S2: a password someone else chose (temporary) must be changed before anything else.
  if (user?.must_change_password && path !== "/change-password") return <Redirect href="/change-password" />;

  return (
    <View style={[styles.row, { backgroundColor: colors.surface }]} testID="dashboard-shell">
      {width >= WIDE_BREAKPOINT ? <Sidebar /> : null}
      <View style={styles.flex}>
        <Stack screenOptions={{ headerShown: false, animation: width >= WIDE_BREAKPOINT ? "none" : "default" }} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: "center", justifyContent: "center" },
  row: { flex: 1, flexDirection: "row" },
  flex: { flex: 1 },
});
