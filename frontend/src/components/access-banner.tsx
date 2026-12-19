import { usePathname, useRouter } from "expo-router";
import { Pressable, Text, View } from "react-native";

import { useAuth } from "@/src/auth";
import { Icon } from "@/src/components/icon";
import { fontSize, makeStyles, spacing, useTheme } from "@/src/theme";

// S1: one line at the top of every dashboard screen saying whether customers can order by QR right now.
export function AccessBanner() {
  const { user } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const styles = useStyles();
  const { colors } = useTheme();
  const a = user?.tenant_access;
  if (!a || path === "/verify-email") return null;
  const isOwner = user?.role === "owner";

  let tone: "error" | "warning" | "info" | null = null;
  let text = "";
  let action: { label: string; go: () => void } | null = null;
  const ended = a.blockers.find((b) => b === "trial_ended" || b === "subscription_ended" || b === "free_access_ended");
  if (ended) {
    tone = "error";
    text = {
      trial_ended: "Your free trial has ended. Customers can't order by QR until you subscribe. Contact us to continue.",
      subscription_ended: "Your subscription has ended. Customers can't order by QR until it's renewed.",
      free_access_ended: "Your free access has ended. Customers can't order by QR until you subscribe. Contact us to continue.",
    }[ended];
  } else if (a.blockers.includes("email_unverified")) {
    tone = "warning";
    text = isOwner ? "Verify your email to start taking QR orders." : "QR ordering starts once the owner verifies their email.";
    if (isOwner) action = { label: "Verify now", go: () => router.push("/verify-email") };
  } else if (a.plan === "trial" && a.days_left !== null) {
    tone = a.days_left <= 7 ? "warning" : "info";
    text = `Free trial: ${a.days_left} ${a.days_left === 1 ? "day" : "days"} left.`;
  }
  if (!tone) return null;

  const bg = tone === "error" ? colors.error : tone === "warning" ? colors.warning : colors.surfaceTertiary;
  const fg = tone === "error" ? colors.onError : tone === "warning" ? colors.onWarning : colors.onSurfaceTertiary;
  return (
    <View style={[styles.bar, { backgroundColor: bg }]} testID={`access-banner-${tone}`}>
      <Icon name={tone === "info" ? "clock-outline" : "alert-circle-outline"} size={18} color={fg} />
      <Text style={[styles.text, { color: fg }]} testID="access-banner-text">{text}</Text>
      {action ? (
        <Pressable onPress={action.go} testID="access-banner-action" hitSlop={8}>
          <Text style={[styles.action, { color: fg }]}>{action.label}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles(() => ({
  bar: { flexDirection: "row", alignItems: "center", gap: spacing.sm, paddingHorizontal: spacing.lg, paddingVertical: spacing.sm },
  text: { flex: 1, fontSize: fontSize.base, fontWeight: "600" },
  action: { fontSize: fontSize.base, fontWeight: "800", textDecorationLine: "underline" },
}));
