import { Text, View } from "react-native";

import { STATUS_LABEL, TicketStatus } from "@/src/orders";
import { fontSize, makeStyles, radius, spacing, ThemeColors, useTheme } from "@/src/theme";

export function statusColors(c: ThemeColors, s: TicketStatus): { bg: string; fg: string } {
  switch (s) {
    case "new":
      return { bg: c.brandPrimary, fg: c.onBrandPrimary };
    case "preparing":
      return { bg: c.warning, fg: c.onWarning };
    case "ready":
      return { bg: c.success, fg: c.onSuccess };
    default:
      return { bg: c.surfaceTertiary, fg: c.onSurfaceTertiary };
  }
}

export function StatusBadge({ status, testID, large }: { status: TicketStatus; testID?: string; large?: boolean }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const { bg, fg } = statusColors(colors, status);
  return (
    <View testID={testID} style={[styles.badge, large && styles.large, { backgroundColor: bg }]}>
      <Text style={[styles.text, large && styles.largeText, { color: fg }]}>{STATUS_LABEL[status]}</Text>
    </View>
  );
}

export function VegMark({ veg }: { veg: boolean }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const color = veg ? colors.success : colors.error;
  return (
    <View accessibilityLabel={veg ? "Vegetarian" : "Non-vegetarian"} style={[styles.veg, { borderColor: color }]}>
      <View style={[styles.vegDot, { backgroundColor: color }]} />
    </View>
  );
}

const useStyles = makeStyles(() => ({
  badge: { alignSelf: "flex-start", borderRadius: radius.pill, paddingHorizontal: spacing.md, paddingVertical: spacing.xs },
  large: { paddingHorizontal: spacing.lg, paddingVertical: spacing.sm },
  text: { fontSize: fontSize.sm, fontWeight: "800" },
  largeText: { fontSize: fontSize.base },
  veg: { width: 14, height: 14, borderWidth: 1.5, borderRadius: 2, alignItems: "center", justifyContent: "center" },
  vegDot: { width: 6, height: 6, borderRadius: 3 },
}));
