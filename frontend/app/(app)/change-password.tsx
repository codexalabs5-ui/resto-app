import { useRouter } from "expo-router";
import { useState } from "react";
import { Text, View } from "react-native";

import { useAuth } from "@/src/auth";
import { ErrorBox, Field } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button } from "@/src/components/ui";
import { homeFor } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing } from "@/src/theme";
import { toastOk } from "@/src/toast";

// S2: change password (Settings), and the forced change after signing in with a temporary password.
export default function ChangePassword() {
  const { user, changePassword, logout } = useAuth();
  const router = useRouter();
  const styles = useStyles();
  const forced = !!user?.must_change_password;
  const [current, setCurrent] = useState("");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (pw.length < 8) return setError("Use at least 8 characters.");
    if (pw !== again) return setError("The two new passwords don't match.");
    setBusy(true);
    setError(null);
    try {
      const me = await changePassword(current, pw);
      toastOk("Password changed. Other devices were signed out.");
      router.replace(homeFor(me.role) as never);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScreenShell testID="change-password-screen" title="Change password" inTabs={forced}>
      <View style={styles.card}>
        {forced ? (
          <Text style={styles.lead} testID="change-password-forced">
            Your password was set by someone else. Choose your own before you continue.
          </Text>
        ) : null}
        <Field label={forced ? "Temporary password" : "Current password"} value={current} onChangeText={setCurrent} secureTextEntry
          autoCapitalize="none" testID="change-current-input" />
        <Field label="New password" value={pw} onChangeText={setPw} secureTextEntry autoCapitalize="none" textContentType="newPassword"
          placeholder="At least 8 characters" testID="change-new-input" />
        <Field label="Type it again" value={again} onChangeText={setAgain} secureTextEntry autoCapitalize="none" textContentType="newPassword"
          testID="change-again-input" onSubmitEditing={() => void submit()} />
        <ErrorBox message={error} testID="change-error" />
        <Button testID="change-submit" label="Change password" onPress={() => void submit()} loading={busy} />
        {forced ? <Button testID="change-logout" label="Log out" variant="secondary" onPress={() => void logout()} /> : null}
      </View>
    </ScreenShell>
  );
}

const useStyles = makeStyles((c) => ({
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.md, maxWidth: 520, width: "100%" },
  lead: { fontSize: fontSize.lg, color: c.onSurface, fontWeight: "600", lineHeight: 22 },
}));
