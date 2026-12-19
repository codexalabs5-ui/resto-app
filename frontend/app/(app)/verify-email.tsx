import { Redirect, useRouter } from "expo-router";
import { useState } from "react";
import { Text, TextInput, View } from "react-native";

import { api } from "@/src/api";
import { queryClient } from "@/src/query-client";
import { useAuth } from "@/src/auth";
import { ErrorBox } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button } from "@/src/components/ui";
import { toastOk } from "@/src/toast";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

// S1: the owner enters the 6-digit code from their email. Customers can order by QR only after this.
export default function VerifyEmail() {
  const { user, refresh } = useAuth();
  const router = useRouter();
  const styles = useStyles();
  const { colors } = useTheme();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"verify" | "resend" | null>(null);

  if (user && user.tenant_access?.email_verified !== false) return <Redirect href="/orders" />;

  const verify = async () => {
    if (!/^\d{6}$/.test(code)) return setError("Enter the 6-digit code from the email.");
    setBusy("verify");
    setError(null);
    try {
      await api("/auth/verify-email", { method: "POST", body: { code } });
      await refresh();
      void queryClient.invalidateQueries({ queryKey: ["onboarding"] });
      toastOk("Email verified. Customers can now order by QR.");
      router.replace("/orders");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const resend = async () => {
    setBusy("resend");
    setError(null);
    try {
      await api("/auth/verify-email/resend", { method: "POST" });
      toastOk(`New code sent to ${user?.email}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <ScreenShell testID="verify-email-screen" title="Verify your email">
      <View style={styles.card}>
        <Text style={styles.lead}>
          We sent a 6-digit code to <Text style={styles.bold}>{user?.email}</Text>. Enter it below.
        </Text>
        <TextInput
          testID="verify-code-input"
          value={code}
          onChangeText={(t) => setCode(t.replace(/\D/g, "").slice(0, 6))}
          placeholder="123456"
          placeholderTextColor={colors.muted}
          keyboardType="number-pad"
          autoComplete="one-time-code"
          textContentType="oneTimeCode"
          maxLength={6}
          onSubmitEditing={verify}
          style={styles.code}
        />
        <ErrorBox message={error} testID="verify-error" />
        <Button testID="verify-submit-button" label="Verify" onPress={verify} loading={busy === "verify"} />
        <Button testID="verify-resend-button" label="Send a new code" variant="secondary" onPress={resend} loading={busy === "resend"} />
      </View>

      <View style={styles.card}>
        <Text style={styles.label}>Your restaurant code</Text>
        <Text style={styles.slug} testID="verify-restaurant-code" selectable>{user?.tenant_slug}</Text>
        <Text style={styles.hint}>
          You and your staff sign in with this code, your email and your password. It is also part of your table QR links.
        </Text>
      </View>

      <Button testID="verify-later-button" label="I'll do it later" variant="secondary" onPress={() => router.replace("/orders")} />
    </ScreenShell>
  );
}

const useStyles = makeStyles((c) => ({
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.md, maxWidth: 520, width: "100%" },
  lead: { fontSize: fontSize.lg, color: c.onSurface, lineHeight: 22 },
  bold: { fontWeight: "700" },
  code: {
    minHeight: 56, borderWidth: 1, borderColor: c.border, borderRadius: radius.md, backgroundColor: c.surfaceTertiary,
    color: c.onSurface, fontSize: 28, letterSpacing: 8, textAlign: "center", fontWeight: "700",
  },
  label: { fontSize: fontSize.sm, color: c.muted, fontWeight: "700", textTransform: "uppercase" },
  slug: { fontSize: fontSize.xl, fontWeight: "800", color: c.brandPrimary },
  hint: { fontSize: fontSize.base, color: c.muted, lineHeight: 20 },
}));
