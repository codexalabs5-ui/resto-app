// Design tokens for this app. Light theme only.Always modify the colors and theme to Dark, Light or Dark and Light according to the design guidelines.
//
// The keys match the "color" block of /app/design_guidelines.json. Fill the
// values from that file (or from the user's brand colors). Keep every key; do
// not add a second theme or colors file; do not write color literals in
// components.
//
// How the names work: a plain key is a background, and its `on` partner is the
// text or icon color that sits on top of it. Always use them as a pair.
//   <View style={{ backgroundColor: colors.brandPrimary }}>
//     <Text style={{ color: colors.onBrandPrimary }}>Continue</Text>
//   </View>
//
// Styling a screen or component: build the sheet with makeStyles so colors
// and layout live together and follow the active scheme:
//   const useStyles = makeStyles((colors) => ({
//     card: { backgroundColor: colors.surfaceSecondary, padding: 16 },
//     title: { color: colors.onSurfaceSecondary, fontSize: 16 },
//   }));
//   function Screen() {
//     const styles = useStyles();
//     return <View style={styles.card}><Text style={styles.title}>Hi</Text></View>;
//   }
// For color props that are not styles (icon color, placeholderTextColor,
// ActivityIndicator) read useTheme().colors inside the component.
// Never call StyleSheet.create with color values at module level; it cannot
// follow the scheme.
//
// To support dark mode later: add `dark` to `themes` with every key filled.
// Nothing else changes; the device setting takes over automatically.
// Feel free to add as many new colors as you need to support the design guidelines.

import { useMemo, useSyncExternalStore } from "react";
import { Appearance, Platform, StyleSheet, useColorScheme } from "react-native";

export type ColorScheme = "light" | "dark";

const light = {
  // ---------------------------------------------------------------------------
  // Surfaces: backgrounds, from the screen down to small fills.
  // Each `on` key is the text and icon color for that background.
  // ---------------------------------------------------------------------------
  surface: "#F9F9F8", // primary canvas, most of every screen
  onSurface: "#1A1A19", // text and icons on the canvas
  surfaceSecondary: "#FFFFFF", // cards, sheets, list rows
  onSurfaceSecondary: "#1A1A19", // text and icons on cards, sheets, rows
  surfaceTertiary: "#F0F0EE", // input backgrounds, chips, deepest nesting
  onSurfaceTertiary: "#4A4A48", // text on inputs and chips; also muted text
  surfaceInverse: "#2A2A28", // tooltips, snackbars, anything popping against the theme
  onSurfaceInverse: "#FFFFFF", // text and icons on the inverse surface
  muted: "#888885", // subdued text on surface: captions, timestamps, placeholders

  // ---------------------------------------------------------------------------
  // Brand: the identity color and the fills built from it.
  // Neutral by default; replace with the design guidelines values.
  // ---------------------------------------------------------------------------
  brand: "#D35400", // base hue, anchor only; Primary, Secondary, Tertiary are weights of it
  onBrand: "#FFFFFF", // text and icons placed directly on brand
  brandPrimary: "#D35400", // primary CTA, active tab indicator, selected states
  onBrandPrimary: "#FFFFFF", // text and icons on brandPrimary
  brandSecondary: "#E67E22", // secondary CTA, less prominent accents
  onBrandSecondary: "#FFFFFF", // text and icons on brandSecondary
  brandTertiary: "#FAD7C3", // chips, tags, badges, subtle brand moments
  onBrandTertiary: "#D35400", // text and icons on brandTertiary

  // ---------------------------------------------------------------------------
  // Status: semantic only, never decorative. Fill for badges, banners and
  // toasts; the `on` key is text on that fill. The plain key is also safe as
  // text on `surface`.
  // ---------------------------------------------------------------------------
  success: "#417505",
  onSuccess: "#FFFFFF",
  warning: "#F5A623",
  onWarning: "#1A1A19",
  error: "#D0021B",
  onError: "#FFFFFF",
  info: "#4A4A48",
  onInfo: "#FFFFFF",

  // ---------------------------------------------------------------------------
  // Lines
  // ---------------------------------------------------------------------------
  border: "#E5E5E3", // hairline outline, 0.5pt or 1pt max: inputs, cards
  borderStrong: "#CCCCCC", // focus rings, selected outlines, 1.5pt max
  divider: "#E5E5E3", // subtle list separators
};

export type ThemeColors = typeof light;

export const defaultScheme = "light" satisfies ColorScheme;

export const themes: { light: ThemeColors; dark?: ThemeColors } = { light };

// In-app theme toggle, only after `dark` exists in `themes`. Call
// setColorScheme("dark"), setColorScheme("light"), or setColorScheme(null) to
// follow the device. Every useTheme() consumer re-renders. Persisting the
// choice and re-applying it on launch is the toggle's job.
export function setColorScheme(scheme: ColorScheme | null) {
  // RN 0.86 re-reads the device scheme only for the literal "unspecified";
  // null would pin useColorScheme() to null and the app to light.
  Appearance.setColorScheme?.(scheme ?? "unspecified");
}

// Keep native surfaces (alerts, pickers, navigation chrome) on the schemes this
// app ships: light only forces light; once `dark` exists the device decides.
// Optional call because react-native-web does not implement it.
setColorScheme?.(themes.dark ? null : defaultScheme);

// Tenant theme (TEN-03/04): the server's resolved theme (same resolver as the customer menu and bill PDF),
// applied app-wide on top of the scheme. Themes are data only: colours, fonts and layout keys.
export const FONT_FAMILIES: Record<string, string | undefined> = {
  system: undefined,
  serif: Platform.select({ ios: "Georgia", android: "serif", default: "Georgia, 'Times New Roman', serif" }),
  rounded: Platform.select({ ios: "Avenir Next", android: "sans-serif-medium", default: "'Trebuchet MS', 'Avenir Next', sans-serif" }),
  mono: Platform.select({ ios: "Menlo", android: "monospace", default: "ui-monospace, Menlo, monospace" }),
};
export type ResolvedTheme = {
  id: string;
  name: string;
  type: string;
  colors: { primary: string; on_primary: string; background: string; surface: string; text: string; muted: string; accent: string };
  fonts: { body: string; heading: string };
  radius: { sm: number; md: number; lg: number };
  spacing: { unit: number };
  layout: { menu_card: "list" | "grid" | "compact"; header: "standard" | "banner" | "centered" };
  assets: { header_image_url: string | null };
};
type Brand = { key: string | null; theme: ResolvedTheme | null; fontFamily: string | undefined };
let brand: Brand = { key: null, theme: null, fontFamily: undefined };
const brandListeners = new Set<() => void>();
export function setBrand(theme?: ResolvedTheme | null) {
  const key = theme ? JSON.stringify(theme) : null;
  if (key === brand.key) return;
  brand = { key, theme: theme ?? null, fontFamily: FONT_FAMILIES[theme?.fonts.body ?? "system"] };
  brandListeners.forEach((l) => l());
}
function subscribeBrand(l: () => void) {
  brandListeners.add(l);
  return () => {
    brandListeners.delete(l);
  };
}
const getBrand = () => brand;

export function useTheme(): { scheme: ColorScheme; colors: ThemeColors; fontFamily: string | undefined } {
  const system = useColorScheme();
  const b = useSyncExternalStore(subscribeBrand, getBrand, getBrand);
  const scheme: ColorScheme = (system === "light" || system === "dark") && themes[system] ? system : defaultScheme;
  const base = themes[scheme] ?? themes.light;
  const colors = useMemo(() => {
    const c = b.theme?.colors;
    if (!c) return base;
    return { ...base, brandPrimary: c.primary, onBrandPrimary: c.on_primary, brandSecondary: c.accent, surface: c.background,
      surfaceSecondary: c.surface, onSurface: c.text, onSurfaceSecondary: c.text, muted: c.muted };
  }, [base, b.theme]);
  return { scheme, colors, fontFamily: b.fontFamily };
}

// Adds the tenant font to every text style (any style with fontSize) that doesn't set one.
function withFont<T extends object>(styles: T, fontFamily: string | undefined): T {
  if (!fontFamily) return styles;
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(styles)) {
    out[k] = v && typeof v === "object" && "fontSize" in v && !("fontFamily" in v) ? { ...v, fontFamily } : v;
  }
  return out as T;
}

// Themed StyleSheet: returns a hook that builds the sheet from the active
// scheme's colors and memoizes it until the scheme changes.
export function makeStyles<T extends StyleSheet.NamedStyles<T> | StyleSheet.NamedStyles<any>>(
  factory: (colors: ThemeColors) => T & StyleSheet.NamedStyles<any>,
): () => T {
  return function useStyles(): T {
    const { colors, fontFamily } = useTheme();
    return useMemo(() => StyleSheet.create(withFont(factory(colors), fontFamily)), [colors, fontFamily]);
  };
}



export const spacing = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, "2xl": 32, "3xl": 48 } as const;
export const radius = { sm: 6, md: 12, lg: 20, pill: 999 } as const;
export const fontSize = { sm: 12, base: 14, lg: 16, xl: 20, "2xl": 24 } as const;
