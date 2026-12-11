import { useEffect } from "react";
import { ActivityIndicator, Pressable, Text, View, ViewStyle } from "react-native";
import Animated, { useAnimatedStyle, useSharedValue, withRepeat, withTiming } from "react-native-reanimated";

import { ROLE_LABEL, Role } from "@/src/api";
import { Icon } from "@/src/components/icon";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

export function Button({
  label,
  onPress,
  loading,
  variant = "primary",
  icon,
  testID,
  accent,
}: {
  label: string;
  onPress: () => void;
  loading?: boolean;
  variant?: "primary" | "secondary" | "danger";
  icon?: string;
  testID?: string;
  accent?: string | null;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const bg =
    variant === "primary" ? (accent ?? colors.brandPrimary) : variant === "danger" ? colors.error : colors.surfaceTertiary;
  const fg = variant === "secondary" ? colors.onSurface : colors.onBrandPrimary;
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      disabled={loading}
      style={({ pressed }) => [styles.button, { backgroundColor: bg, opacity: pressed ? 0.85 : 1 }]}
    >
      {loading ? (
        <ActivityIndicator color={fg} />
      ) : (
        <View style={styles.buttonRow}>
          {icon ? <Icon name={icon} size={20} color={fg} /> : null}
          <Text style={[styles.buttonText, { color: fg }]}>{label}</Text>
        </View>
      )}
    </Pressable>
  );
}

export function RoleBadge({ role, testID }: { role: Role; testID?: string }) {
  const styles = useStyles();
  return (
    <View testID={testID} style={styles.badge}>
      <Text style={styles.badgeText}>{ROLE_LABEL[role]}</Text>
    </View>
  );
}

export function EmptyState({
  icon,
  title,
  message,
  action,
  testID,
}: {
  icon: string;
  title: string;
  message: string;
  action?: React.ReactNode;
  testID?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View testID={testID} style={styles.empty}>
      <View style={styles.emptyIcon}>
        <Icon name={icon} size={36} color={colors.brandPrimary} />
      </View>
      <Text style={styles.emptyTitle}>{title}</Text>
      <Text style={styles.emptyMessage}>{message}</Text>
      {action}
    </View>
  );
}

export function Skeleton({ style }: { style?: ViewStyle }) {
  const styles = useStyles();
  const o = useSharedValue(0.5);
  useEffect(() => {
    o.value = withRepeat(withTiming(1, { duration: 700 }), -1, true);
  }, [o]);
  const anim = useAnimatedStyle(() => ({ opacity: o.value }));
  return <Animated.View style={[styles.skeleton, style, anim]} />;
}

const useStyles = makeStyles((c) => ({
  button: {
    minHeight: 48,
    borderRadius: radius.md,
    paddingHorizontal: spacing.lg,
    alignItems: "center",
    justifyContent: "center",
  },
  buttonRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  buttonText: { fontSize: fontSize.lg, fontWeight: "700" },
  badge: {
    backgroundColor: c.brandTertiary,
    borderRadius: radius.pill,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs,
    alignSelf: "flex-start",
  },
  badgeText: { color: c.onBrandTertiary, fontSize: fontSize.sm, fontWeight: "700" },
  empty: { alignItems: "center", paddingVertical: spacing["3xl"], paddingHorizontal: spacing.xl, gap: spacing.md },
  emptyIcon: {
    width: 80,
    height: 80,
    borderRadius: radius.lg,
    backgroundColor: c.brandTertiary,
    alignItems: "center",
    justifyContent: "center",
  },
  emptyTitle: { fontSize: fontSize.xl, fontWeight: "700", color: c.onSurface, textAlign: "center" },
  emptyMessage: { fontSize: fontSize.base, color: c.muted, textAlign: "center", maxWidth: 420, lineHeight: 20 },
  skeleton: { backgroundColor: c.surfaceTertiary, borderRadius: radius.md },
}));
