import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Location from "expo-location";
import { useEffect, useState } from "react";
import { Linking, Text, View } from "react-native";

import { api } from "@/src/api";
import { Chips, ErrorBox, Field } from "@/src/components/forms";
import { Button } from "@/src/components/ui";
import { fontSize, makeStyles, radius, spacing } from "@/src/theme";
import { toastError, toastOk } from "@/src/toast";

type Mode = "OFF" | "GEOFENCE_THEN_STAFF" | "STAFF_ALWAYS";
type Settings = { presence_mode: Mode; presence_radius_m: number; latitude: number | null; longitude: number | null };
const MODES: { value: Mode; label: string }[] = [
  { value: "GEOFENCE_THEN_STAFF", label: "Location, then staff" },
  { value: "STAFF_ALWAYS", label: "Staff confirms every new phone" },
  { value: "OFF", label: "Off" },
];

// TEN-07: where the restaurant is and how customers prove they're there. Owner/admin edit; billing views.
export function PresenceSettings({ canEdit }: { canEdit: boolean }) {
  const styles = useStyles();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ordering-settings"], queryFn: () => api<Settings>("/ordering-settings") });
  const [form, setForm] = useState({ mode: "GEOFENCE_THEN_STAFF" as Mode, radius: "100", lat: "", lng: "" });
  const [locError, setLocError] = useState<string | null>(null);
  const [blocked, setBlocked] = useState(false);
  const [locating, setLocating] = useState(false);
  useEffect(() => {
    if (q.data)
      setForm({ mode: q.data.presence_mode, radius: String(q.data.presence_radius_m), lat: q.data.latitude?.toString() ?? "", lng: q.data.longitude?.toString() ?? "" });
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = { presence_mode: form.mode, presence_radius_m: Number(form.radius) };
      if (form.lat || form.lng) Object.assign(body, { latitude: Number(form.lat), longitude: Number(form.lng) });
      return api("/ordering-settings", { method: "PUT", body });
    },
    onSuccess: () => { toastOk("Presence settings saved"); return qc.invalidateQueries({ queryKey: ["ordering-settings"] }); },
    onError: (e) => toastError(e),
  });

  // Asked only when the admin taps the button, with the reason shown next to it.
  const fillFromDevice = async () => {
    setLocError(null);
    setLocating(true);
    try {
      let perm = await Location.getForegroundPermissionsAsync();
      if (!perm.granted && perm.canAskAgain) perm = await Location.requestForegroundPermissionsAsync();
      if (!perm.granted) {
        setBlocked(!perm.canAskAgain);
        setLocError("Location permission is off. You can type the coordinates instead.");
        return;
      }
      const p = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.High });
      setForm((f) => ({ ...f, lat: p.coords.latitude.toFixed(6), lng: p.coords.longitude.toFixed(6) }));
    } catch {
      setLocError("Couldn't get your location. Try again near a window, or type the coordinates.");
    } finally {
      setLocating(false);
    }
  };

  if (!q.data) return null;
  const radius = Number(form.radius);
  const radiusError = !Number.isInteger(radius) || radius < 30 || radius > 500 ? "30 to 500 metres" : undefined;
  return (
    <View style={styles.card} testID="settings-presence">
      <Chips label="Presence check" testIDPrefix="settings-presence-mode" value={form.mode} options={MODES}
        onChange={(mode) => canEdit && setForm((f) => ({ ...f, mode }))} />
      <Text style={styles.hint}>Customers must be at the restaurant to order (works on mobile data). Coordinates are never stored for customers.</Text>
      <Field testID="settings-presence-radius" label="Radius (metres)" value={form.radius} editable={canEdit} keyboardType="number-pad"
        onChangeText={(radius) => setForm((f) => ({ ...f, radius: radius.replace(/\D/g, "") }))} error={radiusError} />
      <View style={styles.row}>
        <View style={styles.flex}>
          <Field testID="settings-presence-lat" label="Latitude" value={form.lat} editable={canEdit} keyboardType="numbers-and-punctuation"
            onChangeText={(lat) => setForm((f) => ({ ...f, lat }))} />
        </View>
        <View style={styles.flex}>
          <Field testID="settings-presence-lng" label="Longitude" value={form.lng} editable={canEdit} keyboardType="numbers-and-punctuation"
            onChangeText={(lng) => setForm((f) => ({ ...f, lng }))} />
        </View>
      </View>
      {canEdit ? (
        <>
          <Text style={styles.hint}>Standing in the restaurant? Use this phone&apos;s location to set it.</Text>
          <Button testID="settings-presence-use-location" label="Use my current location" icon="crosshairs-gps" variant="secondary" loading={locating} onPress={() => void fillFromDevice()} />
          {blocked ? <Button testID="settings-presence-open-settings" label="Open Settings" variant="secondary" onPress={() => void Linking.openSettings()} /> : null}
          <ErrorBox message={locError ?? (save.error ? (save.error as Error).message : null)} testID="settings-presence-error" />
          <Button testID="settings-presence-save" label={save.isSuccess && !save.isPending ? "Saved" : "Save presence settings"} loading={save.isPending}
            onPress={() => !radiusError && save.mutate()} />
        </>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.lg, gap: spacing.sm },
  hint: { fontSize: fontSize.sm, color: c.muted },
  row: { flexDirection: "row", gap: spacing.md },
  flex: { flex: 1 },
}));
