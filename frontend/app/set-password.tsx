import { useQuery } from "@tanstack/react-query";
import { Link, useLocalSearchParams, useRouter } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, Text, View } from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api } from "@/src/api";
import { useAuth } from "@/src/auth";
import { ErrorBox, Field } from "@/src/components/forms";
import { Button, EmptyState } from "@/src/components/ui";
import { homeFor } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

type LinkInfo = { purpose: "invite" | "reset"; name: string; email: string; restaurant_name: string | null; restaurant_code: string | null };

// S2 (USR-05): opened from an invite or password-reset link. Setting the password also signs the person in.
export default function SetPassword() {
  const { t } = useLocalSearchParams<{ t?: string }>();
  const { setPassword } = useAuth();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const styles = useStyles();
  const { colors } = useTheme();
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const info = useQuery({
    queryKey: ["public", "password-link", t],
    queryFn: () => api<LinkInfo>(`/auth/password-link?t=${encodeURIComponent(t ?? "")}`),
    enabled: !!t && t.length >= 20,
    retry: false,
  });

  const submit = async () => {
    if (pw.length < 8) return setError("Use at least 8 characters.");
    if (pw !== again) return setError("The two passwords don't match.");
    setBusy(true);
    setError(null);
    try {
      const me = await setPassword(t ?? "", pw);
      router.replace(homeFor(me.role) as never);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  let body;
  if (!t || t.length < 20 || info.isError) {
    body = (
      <EmptyState testID="set-password-invalid" icon="link-variant-off" title="This link isn't working"
        message={info.isError ? (info.error as Error).message : "Open the full link from your message or email."}
        action={<Link href="/forgot-password" style={styles.link}>Get a new link</Link>} />
    );
  } else if (!info.data) {
    body = <ActivityIndicator color={colors.brandPrimary} />;
  } else {
    const d = info.data;
    body = (
      <View style={styles.form}>
        <Text style={styles.title}>{d.purpose === "invite" ? `Welcome, ${d.name}` : "Set a new password"}</Text>
        <Text style={styles.subtitle}>
          {d.purpose === "invite" ? "Choose a password for your account" : "For your account"}
          {d.restaurant_name ? ` at ${d.restaurant_name}` : ""}.
        </Text>
        <View style={styles.card}>
          <Text style={styles.k}>Email</Text>
          <Text style={styles.v} testID="set-password-email">{d.email}</Text>
          {d.restaurant_code ? <>
            <Text style={styles.k}>Restaurant code (you&apos;ll need it to sign in)</Text>
            <Text style={[styles.v, { color: colors.brandPrimary }]} testID="set-password-code">{d.restaurant_code}</Text>
          </> : null}
        </View>
        <Field label="New password" value={pw} onChangeText={setPw} secureTextEntry autoCapitalize="none" textContentType="newPassword"
          placeholder="At least 8 characters" testID="set-password-input" />
        <Field label="Type it again" value={again} onChangeText={setAgain} secureTextEntry autoCapitalize="none" textContentType="newPassword"
          testID="set-password-again" onSubmitEditing={() => void submit()} returnKeyType="go" />
        <ErrorBox message={error} testID="set-password-error" />
        <Button testID="set-password-submit" label="Save password and sign in" onPress={() => void submit()} loading={busy} />
      </View>
    );
  }

  return (
    <KeyboardAwareScrollView testID="set-password-screen" style={styles.root} keyboardShouldPersistTaps="handled" bottomOffset={24}
      contentContainerStyle={[styles.wrap, { paddingTop: insets.top + spacing.xl, paddingBottom: insets.bottom + spacing.xl }]}>
      {body}
    </KeyboardAwareScrollView>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  wrap: { flexGrow: 1, justifyContent: "center", paddingHorizontal: spacing.lg },
  form: { width: "100%", maxWidth: 440, alignSelf: "center", gap: spacing.lg },
  title: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  subtitle: { fontSize: fontSize.base, color: c.muted, marginTop: -spacing.sm },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.md, gap: 2 },
  k: { fontSize: fontSize.sm, color: c.muted },
  v: { fontSize: fontSize.lg, color: c.onSurface, fontWeight: "700", marginBottom: spacing.xs },
  link: { color: c.brandPrimary, fontWeight: "700", fontSize: fontSize.base },
}));
