import { zodResolver } from "@hookform/resolvers/zod";
import { Image } from "expo-image";
import { LinearGradient } from "expo-linear-gradient";
import { Link, Redirect, useRouter } from "expo-router";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { Pressable, ScrollView, Text, TextInput, useWindowDimensions, View } from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { z } from "zod";

import { useAuth } from "@/src/auth";
import { Button } from "@/src/components/ui";
import { homeFor, WIDE_BREAKPOINT } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

const HERO =
  "https://images.unsplash.com/photo-1538334421852-687c439c92f4?crop=entropy&cs=srgb&fm=jpg&q=85&w=1400";

const schema = z.object({
  tenantSlug: z
    .string()
    .trim()
    .regex(/^$|^[a-z0-9][a-z0-9-]*[a-z0-9]$/i, "Use the restaurant code, e.g. spice-route"),
  email: z
    .string()
    .trim()
    .refine((v) => /^\S+@\S+\.\S+$/.test(v) || /^(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}$/.test(v), "Enter your email or 10-digit mobile number"),
  password: z.string().min(1, "Enter your password"),
});
type FormValues = z.infer<typeof schema>;

// Demo shortcuts for the seeded data: development builds only (__DEV__ is false in every production build),
// and only when EXPO_PUBLIC_SHOW_DEMO_ACCOUNTS=true. The seed accounts exist in development databases only.
const SHOW_DEMOS = __DEV__ && process.env.EXPO_PUBLIC_SHOW_DEMO_ACCOUNTS === "true";
const DEMOS = [
  { label: "Spice Route · Owner", tenantSlug: "spice-route", email: "owner@spice-route.example.com", password: "Owner123!" },
  { label: "Spice Route · Billing", tenantSlug: "spice-route", email: "billing@spice-route.example.com", password: "Billing123!" },
  { label: "Spice Route · Counter", tenantSlug: "spice-route", email: "counter1@spice-route.example.com", password: "Counter123!" },
  { label: "Pasta Lane · Owner", tenantSlug: "pasta-lane", email: "owner@pasta-lane.example.com", password: "Owner123!" },
  { label: "Platform admin", tenantSlug: "", email: "superadmin@platform.example.com", password: "Super123!" },
];

export default function Login() {
  const { status, user, login } = useAuth();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const wide = width >= WIDE_BREAKPOINT;
  const styles = useStyles();
  const { colors } = useTheme();
  const [serverError, setServerError] = useState<string | null>(null);

  const { control, handleSubmit, setValue, formState } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { tenantSlug: "", email: "", password: "" },
  });

  if (status === "signedIn" && user) return <Redirect href={homeFor(user.role) as never} />;

  const onSubmit = handleSubmit(async (v) => {
    setServerError(null);
    try {
      const me = await login(v.email, v.password, v.tenantSlug || undefined);
      router.replace(homeFor(me.role) as never);
    } catch (e) {
      setServerError((e as Error).message);
    }
  });

  const field = (
    name: keyof FormValues,
    label: string,
    props: React.ComponentProps<typeof TextInput>,
    hint?: string,
  ) => (
    <Controller
      control={control}
      name={name}
      render={({ field: { value, onChange, onBlur } }) => (
        <View style={styles.field}>
          <Text style={styles.label}>{label}</Text>
          <TextInput
            value={value}
            onChangeText={onChange}
            onBlur={onBlur}
            placeholderTextColor={colors.muted}
            autoCapitalize="none"
            autoCorrect={false}
            style={[styles.input, formState.errors[name] && { borderColor: colors.error }]}
            {...props}
          />
          {formState.errors[name] ? (
            <Text style={styles.error} testID={`login-${name}-error`}>
              {formState.errors[name]?.message}
            </Text>
          ) : hint ? (
            <Text style={styles.hint}>{hint}</Text>
          ) : null}
        </View>
      )}
    />
  );

  const form = (
    <View style={styles.form}>
      <Text style={styles.title}>Staff sign in</Text>
      <Text style={styles.subtitle}>Orders, tickets and billing for your restaurant.</Text>

      {field(
        "tenantSlug",
        "Restaurant code",
        { placeholder: "spice-route", testID: "login-tenant-input" },
        "Leave blank if you're a platform admin.",
      )}
      {field("email", "Email or mobile number", {
        placeholder: "you@restaurant.com or 98765 43210",
        keyboardType: "email-address",
        textContentType: "username",
        testID: "login-email-input",
      })}
      {field("password", "Password", {
        placeholder: "••••••••",
        secureTextEntry: true,
        textContentType: "password",
        testID: "login-password-input",
        onSubmitEditing: onSubmit,
        returnKeyType: "go",
      })}

      {serverError ? (
        <View style={styles.serverError} testID="login-server-error">
          <Text style={styles.serverErrorText}>{serverError}</Text>
        </View>
      ) : null}

      <Button testID="login-submit-button" label="Sign in" onPress={onSubmit} loading={formState.isSubmitting} />
      <Link href="/forgot-password" style={styles.forgot} testID="login-forgot-link">Forgot password?</Link>
      <Text style={styles.signupText}>
        New restaurant?{" "}
        <Link href="/signup" style={styles.signupLink} testID="login-signup-link">Start a free 30-day trial</Link>
      </Text>

      {SHOW_DEMOS ? <>
      <Text style={styles.demoTitle}>Demo accounts</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.demoRow}>
        {DEMOS.map((d, i) => (
          <Pressable
            key={d.label}
            testID={`login-demo-chip-${i}`}
            style={styles.chip}
            onPress={() => {
              setValue("tenantSlug", d.tenantSlug);
              setValue("email", d.email);
              setValue("password", d.password);
              setServerError(null);
            }}
          >
            <Text style={styles.chipText}>{d.label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      </> : null}
    </View>
  );

  if (wide) {
    return (
      <View style={styles.wideRoot} testID="login-screen">
        <View style={styles.wideHero}>
          <Image source={{ uri: HERO }} style={styles.fill} contentFit="cover" />
          <LinearGradient colors={["transparent", colors.surfaceInverse]} style={styles.fill} />
          <View style={styles.heroCopy}>
            <Text style={styles.heroTitle}>Restaurant Ecosystem</Text>
            <Text style={styles.heroText}>Table QR ordering, counter tickets and billing in one place.</Text>
          </View>
        </View>
        <KeyboardAwareScrollView contentContainerStyle={styles.wideFormWrap} bottomOffset={24}>
          {form}
        </KeyboardAwareScrollView>
      </View>
    );
  }

  return (
    <KeyboardAwareScrollView
      testID="login-screen"
      style={styles.root}
      contentContainerStyle={{ paddingBottom: insets.bottom + spacing.xl }}
      bottomOffset={24}
      keyboardShouldPersistTaps="handled"
    >
      <View style={[styles.banner, { height: Math.max(200, height * 0.28) }]}>
        <Image source={{ uri: HERO }} style={styles.fill} contentFit="cover" />
        <LinearGradient colors={["transparent", colors.surfaceInverse]} style={styles.fill} />
        <Text style={[styles.bannerTitle, { top: insets.top + spacing.lg }]}>Restaurant Ecosystem</Text>
      </View>
      <View style={styles.phoneForm}>{form}</View>
    </KeyboardAwareScrollView>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  fill: { position: "absolute", top: 0, left: 0, right: 0, bottom: 0 },
  banner: { width: "100%", overflow: "hidden" },
  bannerTitle: {
    position: "absolute",
    left: spacing.lg,
    color: c.onSurfaceInverse,
    fontSize: fontSize.xl,
    fontWeight: "800",
  },
  phoneForm: {
    marginTop: -spacing.xl,
    backgroundColor: c.surface,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.xl,
  },
  wideRoot: { flex: 1, flexDirection: "row", backgroundColor: c.surface },
  wideHero: { flex: 1, overflow: "hidden", justifyContent: "flex-end" },
  heroCopy: { padding: spacing["2xl"], gap: spacing.sm },
  heroTitle: { color: c.onSurfaceInverse, fontSize: 32, fontWeight: "800" },
  heroText: { color: c.onSurfaceInverse, fontSize: fontSize.lg, maxWidth: 420, lineHeight: 24 },
  wideFormWrap: { flexGrow: 1, justifyContent: "center", padding: spacing["2xl"] },
  form: { width: "100%", maxWidth: 420, alignSelf: "center", gap: spacing.lg },
  title: { fontSize: fontSize["2xl"], fontWeight: "800", color: c.onSurface },
  subtitle: { fontSize: fontSize.base, color: c.muted, marginTop: -spacing.sm },
  field: { gap: spacing.xs },
  label: { fontSize: fontSize.base, fontWeight: "600", color: c.onSurface },
  input: {
    minHeight: 48,
    borderWidth: 1,
    borderColor: c.border,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    backgroundColor: c.surfaceSecondary,
    color: c.onSurface,
    fontSize: fontSize.lg,
  },
  hint: { fontSize: fontSize.sm, color: c.muted },
  error: { fontSize: fontSize.sm, color: c.error },
  serverError: { backgroundColor: c.error, borderRadius: radius.md, padding: spacing.md },
  serverErrorText: { color: c.onError, fontSize: fontSize.base, fontWeight: "600" },
  forgot: { color: c.brandPrimary, fontWeight: "600", fontSize: fontSize.base, textAlign: "center" },
  signupText: { fontSize: fontSize.base, color: c.muted, textAlign: "center" },
  signupLink: { color: c.brandPrimary, fontWeight: "700" },
  demoTitle: { fontSize: fontSize.sm, color: c.muted, fontWeight: "700", textTransform: "uppercase", marginTop: spacing.sm },
  demoRow: { gap: spacing.sm, paddingRight: spacing.lg },
  chip: {
    height: 36,
    flexShrink: 0,
    justifyContent: "center",
    paddingHorizontal: spacing.md,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: c.border,
    backgroundColor: c.surfaceSecondary,
  },
  chipText: { fontSize: fontSize.sm, color: c.onSurfaceSecondary, fontWeight: "600" },
}));
