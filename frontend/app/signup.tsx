import { zodResolver } from "@hookform/resolvers/zod";
import { Link, Redirect, useRouter } from "expo-router";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Text, View } from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { z } from "zod";

import { useAuth } from "@/src/auth";
import { CField, ErrorBox } from "@/src/components/forms";
import { Icon } from "@/src/components/icon";
import { Button } from "@/src/components/ui";
import { homeFor } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

// S1: a restaurant owner signs up; the restaurant starts on a free trial and the owner is signed in straight away.
const schema = z.object({
  restaurant_name: z.string().trim().min(2, "Enter your restaurant's name"),
  owner_name: z.string().trim().min(1, "Enter your name"),
  email: z.string().trim().email("Enter a valid email"),
  phone: z
    .string()
    .trim()
    .regex(/^(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}$/, "Enter a 10-digit mobile number"),
  city: z.string().trim().min(1, "Enter your city"),
  password: z.string().min(8, "At least 8 characters").max(72, "At most 72 characters"),
});
type FormValues = z.infer<typeof schema>;

const PERKS = ["QR ordering at every table", "Kitchen tickets and live order board", "Bills with GST, cash and UPI"];

export default function Signup() {
  const { status, user, signup } = useAuth();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const styles = useStyles();
  const { colors } = useTheme();
  const [serverError, setServerError] = useState<string | null>(null);
  const { control, handleSubmit, formState } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { restaurant_name: "", owner_name: "", email: "", phone: "", city: "", password: "" },
  });

  if (status === "signedIn" && user && !formState.isSubmitting) return <Redirect href={homeFor(user.role) as never} />;

  const onSubmit = handleSubmit(async (v) => {
    setServerError(null);
    try {
      await signup(v);
      router.replace("/verify-email");
    } catch (e) {
      setServerError((e as Error).message);
    }
  });

  return (
    <KeyboardAwareScrollView
      testID="signup-screen"
      style={styles.root}
      contentContainerStyle={[styles.wrap, { paddingTop: insets.top + spacing.xl, paddingBottom: insets.bottom + spacing.xl }]}
      bottomOffset={24}
      keyboardShouldPersistTaps="handled"
    >
      <View style={styles.form}>
        <Text style={styles.title}>Start your free trial</Text>
        <Text style={styles.subtitle}>30 days free. No card needed. Set up your restaurant in minutes.</Text>
        <View style={styles.perks}>
          {PERKS.map((p) => (
            <View key={p} style={styles.perk}>
              <Icon name="check-circle" size={18} color={colors.success} />
              <Text style={styles.perkText}>{p}</Text>
            </View>
          ))}
        </View>

        <CField control={control} name="restaurant_name" label="Restaurant name" placeholder="See and Eats" testID="signup-restaurant-input" />
        <CField control={control} name="owner_name" label="Your name" placeholder="Full name" autoComplete="name" testID="signup-name-input" />
        <CField control={control} name="email" label="Email" placeholder="you@restaurant.com" keyboardType="email-address"
          autoCapitalize="none" autoCorrect={false} autoComplete="email" hint="We'll send a code to verify it." testID="signup-email-input" />
        <CField control={control} name="phone" label="Mobile number" placeholder="98765 43210" keyboardType="phone-pad"
          autoComplete="tel" testID="signup-phone-input" />
        <CField control={control} name="city" label="City" placeholder="Ludhiana" testID="signup-city-input" />
        <CField control={control} name="password" label="Password" placeholder="At least 8 characters" secureTextEntry
          autoCapitalize="none" textContentType="newPassword" testID="signup-password-input" onSubmitEditing={onSubmit} returnKeyType="go" />

        <ErrorBox message={serverError} testID="signup-server-error" />
        <Button testID="signup-submit-button" label="Create my restaurant" onPress={onSubmit} loading={formState.isSubmitting} />
        <Text style={styles.small}>
          Already have an account?{" "}
          <Link href="/login" style={styles.link} testID="signup-login-link">Sign in</Link>
        </Text>
      </View>
    </KeyboardAwareScrollView>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  wrap: { flexGrow: 1, justifyContent: "center", paddingHorizontal: spacing.lg },
  form: { width: "100%", maxWidth: 460, alignSelf: "center", gap: spacing.lg },
  title: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  subtitle: { fontSize: fontSize.base, color: c.muted, marginTop: -spacing.sm },
  perks: { gap: spacing.xs, backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.md },
  perk: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  perkText: { fontSize: fontSize.base, color: c.onSurface },
  small: { fontSize: fontSize.base, color: c.muted, textAlign: "center" },
  link: { color: c.brandPrimary, fontWeight: "700" },
}));
