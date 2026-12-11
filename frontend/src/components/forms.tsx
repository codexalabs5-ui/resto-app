import { ReactNode } from "react";
import { Control, Controller, FieldValues, Path } from "react-hook-form";
import { Modal, Pressable, ScrollView, Switch, Text, TextInput, TextInputProps, useWindowDimensions, View } from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Icon } from "@/src/components/icon";
import { Button } from "@/src/components/ui";
import { WIDE_BREAKPOINT } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

// Bottom sheet on phones, centred dialog on tablet/web.
export function Sheet({ visible, title, onClose, children, footer, testID }: {
  visible: boolean; title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; testID?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const wide = useWindowDimensions().width >= WIDE_BREAKPOINT;
  return (
    <Modal visible={visible} transparent animationType={wide ? "fade" : "slide"} onRequestClose={onClose}>
      <View style={[styles.backdrop, wide && styles.center]}>
        <Pressable style={styles.fill} onPress={onClose} testID={testID ? `${testID}-backdrop` : undefined} />
        <View testID={testID} style={[styles.panel, wide ? styles.dialog : { paddingBottom: insets.bottom + spacing.lg }]}>
          <View style={styles.head}>
            <Text style={styles.title} numberOfLines={1}>{title}</Text>
            <Pressable testID={testID ? `${testID}-close` : undefined} onPress={onClose} hitSlop={8} style={styles.close}>
              <Icon name="close" size={22} color={colors.muted} />
            </Pressable>
          </View>
          <KeyboardAwareScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled" bottomOffset={24}>
            {children}
          </KeyboardAwareScrollView>
          {footer ? <View style={styles.footer}>{footer}</View> : null}
        </View>
      </View>
    </Modal>
  );
}

export function Field({ label, error, hint, ...props }: TextInputProps & { label: string; error?: string; hint?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{label}</Text>
      <TextInput placeholderTextColor={colors.muted} style={[styles.input, error ? { borderColor: colors.error } : null]} {...props} />
      {error ? <Text style={styles.error}>{error}</Text> : hint ? <Text style={styles.hint}>{hint}</Text> : null}
    </View>
  );
}

// react-hook-form bound text field.
export function CField<T extends FieldValues>({ control, name, ...props }: TextInputProps & { control: Control<T>; name: Path<T>; label: string; hint?: string }) {
  return (
    <Controller control={control} name={name} render={({ field, fieldState }) => (
      <Field {...props} value={field.value ?? ""} onChangeText={field.onChange} onBlur={field.onBlur} error={fieldState.error?.message} />
    )} />
  );
}

export function Chips<V extends string | number>({ label, options, value, onChange, testIDPrefix, error }: {
  label?: string; options: { value: V; label: string; color?: string }[]; value: V | V[]; onChange: (v: V) => void; testIDPrefix: string; error?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const selected = (v: V) => (Array.isArray(value) ? value.includes(v) : value === v);
  return (
    <View style={styles.field}>
      {label ? <Text style={styles.label}>{label}</Text> : null}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chipRow}>
        {options.map((o) => (
          <Pressable key={String(o.value)} testID={`${testIDPrefix}-${o.value}`} onPress={() => onChange(o.value)}
            style={[styles.chip, selected(o.value) && { backgroundColor: colors.brandTertiary, borderColor: colors.brandPrimary }]}>
            {o.color ? <View style={[styles.dot, { backgroundColor: o.color }]} /> : null}
            <Text style={[styles.chipText, selected(o.value) && { color: colors.brandPrimary }]}>{o.label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      {error ? <Text style={styles.error}>{error}</Text> : null}
    </View>
  );
}

export function SwitchRow({ label, value, onChange, testID }: { label: string; value: boolean; onChange: (v: boolean) => void; testID: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.switchRow}>
      <Text style={styles.label}>{label}</Text>
      <Switch testID={testID} value={value} onValueChange={onChange} trackColor={{ true: colors.brandPrimary, false: colors.surfaceTertiary }} />
    </View>
  );
}

export function Confirm({ visible, title, message, confirmLabel, onConfirm, onClose, loading, testID }: {
  visible: boolean; title: string; message: string; confirmLabel: string; onConfirm: () => void; onClose: () => void; loading?: boolean; testID: string;
}) {
  const styles = useStyles();
  return (
    <Sheet visible={visible} title={title} onClose={onClose} testID={testID}
      footer={<View style={styles.actions}>
        <View style={styles.flex}><Button testID={`${testID}-cancel`} label="Cancel" variant="secondary" onPress={onClose} /></View>
        <View style={styles.flex}><Button testID={`${testID}-confirm`} label={confirmLabel} variant="danger" onPress={onConfirm} loading={loading} /></View>
      </View>}>
      <Text style={styles.message}>{message}</Text>
    </Sheet>
  );
}

export function ErrorBox({ message, testID }: { message: string | null; testID?: string }) {
  const styles = useStyles();
  return message ? <View style={styles.errorBox} testID={testID}><Text style={styles.errorBoxText}>{message}</Text></View> : null;
}

export function SmallButton({ label, icon, onPress, testID, tone }: { label: string; icon: string; onPress: () => void; testID: string; tone?: "danger" }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const color = tone === "danger" ? colors.error : colors.brandPrimary;
  return (
    <Pressable testID={testID} onPress={onPress} style={({ pressed }) => [styles.small, pressed && { backgroundColor: colors.surfaceTertiary }]}>
      <Icon name={icon} size={18} color={color} />
      <Text style={[styles.smallText, { color }]}>{label}</Text>
    </Pressable>
  );
}

const useStyles = makeStyles((c) => ({
  backdrop: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.4)" },
  center: { justifyContent: "center", alignItems: "center" },
  fill: { position: "absolute", top: 0, left: 0, right: 0, bottom: 0 },
  panel: { backgroundColor: c.surface, borderTopLeftRadius: radius.lg, borderTopRightRadius: radius.lg, maxHeight: "90%" },
  dialog: { width: "100%", maxWidth: 560, borderRadius: radius.lg, paddingBottom: spacing.lg },
  head: { flexDirection: "row", alignItems: "center", paddingHorizontal: spacing.lg, paddingTop: spacing.lg, gap: spacing.md },
  title: { flex: 1, fontSize: fontSize.xl, fontWeight: "800", color: c.onSurface },
  close: { width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  body: { padding: spacing.lg, gap: spacing.lg },
  footer: { paddingHorizontal: spacing.lg, paddingTop: spacing.sm },
  actions: { flexDirection: "row", gap: spacing.md },
  flex: { flex: 1 },
  message: { fontSize: fontSize.lg, color: c.onSurfaceSecondary, lineHeight: 22 },
  field: { gap: spacing.xs },
  label: { fontSize: fontSize.base, fontWeight: "600", color: c.onSurface },
  input: { minHeight: 48, borderWidth: 1, borderColor: c.border, borderRadius: radius.md, paddingHorizontal: spacing.md, backgroundColor: c.surfaceSecondary, color: c.onSurface, fontSize: fontSize.lg },
  hint: { fontSize: fontSize.sm, color: c.muted },
  error: { fontSize: fontSize.sm, color: c.error },
  chipRow: { gap: spacing.sm, paddingRight: spacing.lg },
  chip: { height: 36, flexShrink: 0, flexDirection: "row", alignItems: "center", gap: spacing.xs, paddingHorizontal: spacing.md, borderRadius: radius.pill, borderWidth: 1, borderColor: c.border, backgroundColor: c.surfaceSecondary },
  chipText: { fontSize: fontSize.sm, fontWeight: "600", color: c.onSurfaceSecondary },
  dot: { width: 12, height: 12, borderRadius: 6 },
  switchRow: { minHeight: 48, flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  errorBox: { backgroundColor: c.error, borderRadius: radius.md, padding: spacing.md },
  errorBoxText: { color: c.onError, fontSize: fontSize.base, fontWeight: "600" },
  small: { minHeight: 44, flexDirection: "row", alignItems: "center", gap: spacing.xs, paddingHorizontal: spacing.md, borderRadius: radius.md },
  smallText: { fontSize: fontSize.base, fontWeight: "700" },
}));
