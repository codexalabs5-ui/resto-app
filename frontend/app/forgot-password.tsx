import { Link } from "expo-router";
import { useState } from "react";
import { Text, View } from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api } from "@/src/api";
import { ErrorBox, Field } from "@/src/components/forms";
import { Button } from "@/src/components/ui";
import { fontSize, makeStyles, radius, spacing } from "@/src/theme";

// S2 (USR-05): "Forgot password". The reset link goes to the account's email; the answer is the same either way.
export default function ForgotPassword() {
  const insets = useSafeAreaInsets();
  const styles = useStyles();
  const [slug, setSlug] = useState("");
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) return setError("Enter the email you sign in with.");
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ message: string }>("/auth/forgot-password", {
        method: "POST", body: { email: email.trim(), tenant_slug: slug.trim().toLowerCase() || null },
      });
      setSent(r.message);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <KeyboardAwareScrollView testID="forgot-password-screen" style={styles.root} keyboardShouldPersistTaps="handled" bottomOffset={24}
      contentContainerStyle={[styles.wrap, { paddingTop: insets.top + spacing.xl, paddingBottom: insets.bottom + spacing.xl }]}>
      <View style={styles.form}>
        <Text style={styles.title}>Forgot your password?</Text>
        {sent ? (
          <View style={styles.card} testID="forgot-password-sent">
            <Text style={styles.text}>{sent}</Text>
            <Text style={styles.hint}>The link works for 1 hour. Check your spam folder too. No email? Ask your restaurant owner to send you a reset link from the Users screen.</Text>
          </View>
        ) : (
          <>
            <Text style={styles.subtitle}>We&apos;ll email you a link to set a new password.</Text>
            <Field label="Restaurant code" value={slug} onChangeText={setSlug} placeholder="see-and-eats" autoCapitalize="none" autoCorrect={false}
              hint="Leave blank if you're a platform admin." testID="forgot-tenant-input" />
            <Field label="Email" value={email} onChangeText={setEmail} placeholder="you@restaurant.com" keyboardType="email-address"
              autoCapitalize="none" autoCorrect={false} testID="forgot-email-input" onSubmitEditing={() => void submit()} />
            <ErrorBox message={error} testID="forgot-error" />
            <Button testID="forgot-submit" label="Email me a link" onPress={() => void submit()} loading={busy} />
          </>
        )}
        <Link href="/login" style={styles.link} testID="forgot-back-link">Back to sign in</Link>
      </View>
    </KeyboardAwareScrollView>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  wrap: { flexGrow: 1, justifyContent: "center", paddingHorizontal: spacing.lg },
  form: { width: "100%", maxWidth: 440, alignSelf: "center", gap: spacing.lg },
  title: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  subtitle: { fontSize: fontSize.base, color: c.muted, marginTop: -spacing.sm },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.sm },
  text: { fontSize: fontSize.lg, color: c.onSurface, fontWeight: "600" },
  hint: { fontSize: fontSize.sm, color: c.muted, lineHeight: 18 },
  link: { color: c.brandPrimary, fontWeight: "700", fontSize: fontSize.base, textAlign: "center" },
}));
