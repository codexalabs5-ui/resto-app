import { useMutation, useQuery } from "@tanstack/react-query";
import { Image } from "expo-image";
import * as ImagePicker from "expo-image-picker";
import { useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";

import { api, apiUpload, Branding as BrandingT, fileUrl } from "@/src/api";
import { useAuth } from "@/src/auth";
import { Chips, ErrorBox, Field } from "@/src/components/forms";
import { Icon } from "@/src/components/icon";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button, Skeleton } from "@/src/components/ui";
import { toastError, toastOk } from "@/src/toast";
import { FONT_FAMILIES, fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

type ThemeRow = { id: string; name: string; type: string; is_premium: boolean; entitled: boolean; primary: string; accent: string };
const FONT_LABEL: Record<string, string> = { system: "System", serif: "Serif", rounded: "Rounded", mono: "Mono" };
const HEX = /^#[0-9A-Fa-f]{6}$/;

export default function Branding() {
  const { refresh } = useAuth();
  const q = useQuery({ queryKey: ["branding"], queryFn: () => api<BrandingT>("/branding") });
  const themes = useQuery({ queryKey: ["themes"], queryFn: () => api<ThemeRow[]>("/themes") });
  const locked = (themes.data ?? []).filter((t) => !t.entitled);
  const [preset, setPreset] = useState("terracotta");
  const [color, setColor] = useState("");
  const [font, setFont] = useState("system");
  const [logo, setLogo] = useState<{ key: string | null; url: string | null }>({ key: null, url: null });
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const styles = useStyles();
  const { colors } = useTheme();

  useEffect(() => {
    if (!q.data) return;
    setPreset(q.data.theme_preset);
    setColor(q.data.primary_color === q.data.presets[q.data.theme_preset] ? "" : q.data.primary_color);
    setFont(q.data.font);
    setLogo({ key: q.data.logo_key, url: q.data.logo_url });
  }, [q.data]);

  const effective = HEX.test(color) ? color : (q.data?.presets[preset] ?? colors.brandPrimary);
  const save = useMutation({
    mutationFn: () => api<BrandingT>("/branding", { method: "PUT", body: { theme_preset: preset, primary_color: HEX.test(color) ? color : null, font, logo_key: logo.key } }),
    onSuccess: async () => { setSaved(true); toastOk("Branding saved"); await refresh(); await q.refetch(); },
    onError: (e) => { setError((e as Error).message); toastError(e); },
  });

  const pickLogo = async () => {
    const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ["images"], quality: 0.9 });
    if (res.canceled) return;
    const a = res.assets[0];
    setError(null);
    try {
      const up = await apiUpload({ uri: a.uri, name: a.fileName ?? "logo.png", mimeType: a.mimeType ?? "image/png" });
      setLogo({ key: up.key, url: up.url });
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <ScreenShell testID="branding-screen" title="Branding" subtitle="Logo, colours and font" navKey="branding"
      action={<Button testID="branding-save-button" label="Save" icon="content-save-outline" loading={save.isPending}
        onPress={() => { setError(null); setSaved(false); if (color && !HEX.test(color)) setError("Colour must look like #D35400"); else save.mutate(); }} />}>
      <ErrorBox message={error} testID="branding-error" />
      {saved ? <Text style={styles.saved} testID="branding-saved">Saved. The new look is live for staff and customers.</Text> : null}
      {q.isLoading ? <Skeleton style={{ height: 220 }} /> : (
        <>
          <View style={styles.card}>
            <Text style={styles.label}>Logo</Text>
            <View style={styles.row}>
              {logo.url ? <Image testID="branding-logo-preview" source={{ uri: fileUrl(logo.url)! }} style={styles.logo} contentFit="cover" /> : (
                <View style={[styles.logo, { backgroundColor: effective }]} />
              )}
              <Button testID="branding-logo-upload-button" label="Upload logo" icon="upload" variant="secondary" onPress={() => void pickLogo()} />
            </View>
            <Text style={styles.hint}>PNG, JPG or WebP, up to 2 MB. Square works best.</Text>
          </View>
          <View style={styles.card}>
            <Chips label="Theme preset" testIDPrefix="branding-preset" value={preset} onChange={(v) => { setPreset(v); setColor(""); }}
              options={(themes.data ?? []).filter((t) => t.entitled).map((t) => ({ value: t.id, label: t.is_premium ? `${t.name} (premium)` : t.name, color: t.primary }))} />
            {locked.length ? <Text style={styles.hint} testID="branding-locked-themes">Premium, not available yet: {locked.map((t) => t.name).join(", ")}</Text> : null}
            <Field label="Custom primary colour (optional)" testID="branding-color-input" value={color} onChangeText={setColor}
              placeholder={q.data?.presets[preset]} autoCapitalize="none" hint="Overrides the preset, e.g. #8E44AD" />
            <Chips label="Font" testIDPrefix="branding-font" value={font} onChange={setFont}
              options={(q.data?.fonts ?? []).map((f) => ({ value: f, label: FONT_LABEL[f] ?? f }))} />
          </View>
          <View style={styles.card} testID="branding-preview">
            <Text style={styles.label}>Preview</Text>
            <View style={[styles.previewBar, { backgroundColor: effective }]}>
              <Text style={[styles.previewTitle, { fontFamily: FONT_FAMILIES[font] }]}>{q.data?.name}</Text>
            </View>
            <Text style={[styles.previewText, { fontFamily: FONT_FAMILIES[font] }]}>Butter Chicken · ₹420.00</Text>
            <Pressable style={[styles.previewButton, { backgroundColor: effective }]}>
              <Icon name="cart-outline" size={18} color={colors.onBrandPrimary} />
              <Text style={[styles.previewButtonText, { fontFamily: FONT_FAMILIES[font] }]}>Add to order</Text>
            </Pressable>
          </View>
        </>
      )}
    </ScreenShell>
  );
}

const useStyles = makeStyles((c) => ({
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.md },
  label: { fontSize: fontSize.sm, color: c.muted, fontWeight: "700", textTransform: "uppercase" },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.lg },
  logo: { width: 72, height: 72, borderRadius: radius.md },
  hint: { fontSize: fontSize.sm, color: c.muted },
  saved: { fontSize: fontSize.base, color: c.success, fontWeight: "600" },
  previewBar: { borderRadius: radius.md, padding: spacing.lg },
  previewTitle: { color: c.onBrandPrimary, fontSize: fontSize.xl, fontWeight: "800" },
  previewText: { fontSize: fontSize.lg, color: c.onSurface },
  previewButton: { minHeight: 44, borderRadius: radius.md, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: spacing.sm, alignSelf: "flex-start", paddingHorizontal: spacing.lg },
  previewButtonText: { color: c.onBrandPrimary, fontSize: fontSize.base, fontWeight: "700" },
}));
