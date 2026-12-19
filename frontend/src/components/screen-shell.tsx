import { useRouter } from "expo-router";
import { ReactNode } from "react";
import { Pressable, RefreshControl, ScrollView, Text, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useAuth } from "@/src/auth";
import { AccessBanner } from "@/src/components/access-banner";
import { Icon } from "@/src/components/icon";
import { EmptyState, RoleBadge } from "@/src/components/ui";
import { canSee, NavKey, usesNativeTabs, WIDE_BREAKPOINT } from "@/src/navigation";
import { fontSize, makeStyles, spacing, useTheme } from "@/src/theme";

type Props = {
  title: string;
  subtitle?: string;
  navKey?: NavKey;
  inTabs?: boolean;
  refreshing?: boolean;
  onRefresh?: () => void;
  children: ReactNode;
  testID?: string;
  action?: ReactNode; // header buttons
  toolbar?: ReactNode; // sticky row under the header (e.g. segment chips)
};

// Sticky header + scrolling body. Applies the role guard for the section.
export function ScreenShell({ title, subtitle, navKey, inTabs, refreshing, onRefresh, children, testID, action, toolbar }: Props) {
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const wide = width >= WIDE_BREAKPOINT;
  const { user } = useAuth();
  const router = useRouter();
  const styles = useStyles();
  const { colors } = useTheme();

  const allowed = !navKey || canSee(user?.role, navKey);
  const showBack = !wide && !inTabs;
  const bottom = inTabs ? (usesNativeTabs ? insets.bottom : 0) : insets.bottom;

  return (
    <View style={styles.root} testID={testID}>
      <View style={[styles.header, { paddingTop: insets.top + spacing.md }]}>
        {showBack ? (
          <Pressable
            testID="screen-back-button"
            onPress={() => (router.canGoBack() ? router.back() : router.replace("/more"))}
            style={styles.back}
            hitSlop={8}
          >
            <Icon name="chevron-left" size={28} color={colors.onSurface} />
          </Pressable>
        ) : null}
        <View style={styles.headerText}>
          <Text style={styles.title} numberOfLines={1} testID="screen-title">
            {title}
          </Text>
          {subtitle ? (
            <Text style={styles.subtitle} numberOfLines={1}>
              {subtitle}
            </Text>
          ) : null}
        </View>
        {allowed ? action : null}
        {user && !(allowed && action) ? <RoleBadge role={user.role} testID="header-role-badge" /> : null}
      </View>
      <AccessBanner />
      {allowed && toolbar ? <View style={styles.toolbar}>{toolbar}</View> : null}
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={[styles.content, { paddingBottom: bottom + spacing.xl }]}
        refreshControl={onRefresh ? <RefreshControl refreshing={!!refreshing} onRefresh={onRefresh} /> : undefined}
      >
        {allowed ? (
          children
        ) : (
          <EmptyState
            testID="no-access-state"
            icon="lock-outline"
            title="No access"
            message="Your role doesn't include this section. Ask your restaurant owner if you need access."
          />
        )}
      </ScrollView>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.md,
    backgroundColor: c.surfaceSecondary,
    borderBottomWidth: 1,
    borderBottomColor: c.border,
  },
  toolbar: { height: 56, justifyContent: "center", paddingHorizontal: spacing.lg, backgroundColor: c.surfaceSecondary, borderBottomWidth: 1, borderBottomColor: c.border },
  back: { width: 44, height: 44, alignItems: "center", justifyContent: "center", marginLeft: -spacing.sm },
  headerText: { flex: 1 },
  title: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  subtitle: { fontSize: fontSize.base, color: c.muted, marginTop: 2 },
  scroll: { flex: 1 },
  content: { padding: spacing.lg, gap: spacing.lg, maxWidth: 1200, width: "100%", alignSelf: "center" },
}));
