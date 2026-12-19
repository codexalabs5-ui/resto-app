import { useState } from "react";
import { Linking, Platform, Share, Text, View } from "react-native";

import { AccessLink } from "@/src/api";
import { Sheet } from "@/src/components/forms";
import { Button } from "@/src/components/ui";
import { fontSize, makeStyles, radius, spacing } from "@/src/theme";
import { toastError, toastOk } from "@/src/toast";

// S2: share a one-time password link with the person (WhatsApp, copy, or the phone's share sheet).
export function ShareLinkSheet({ link, name, phone, restaurantCode, onClose }: {
  link: AccessLink; name: string; phone?: string | null; restaurantCode?: string | null; onClose: () => void;
}) {
  const styles = useStyles();
  const [openedAt] = useState(() => Date.now());
  const days = Math.max(1, Math.round((new Date(link.expires_at).getTime() - openedAt) / 86_400_000));
  const valid = link.purpose === "invite" ? `${days} days` : "24 hours";
  const message =
    (link.purpose === "invite" ? `Hi ${name}, you've been given an account.` : `Hi ${name}, here's your password reset link.`) +
    ` Open this link to set your password (valid for ${valid}, works once):\n${link.url}` +
    (restaurantCode ? `\nRestaurant code: ${restaurantCode}` : "");

  const whatsapp = () => {
    const to = phone ? phone.replace(/\D/g, "") : "";
    void Linking.openURL(`https://wa.me/${to}?text=${encodeURIComponent(message)}`);
  };
  const copy = async () => {
    try {
      if (Platform.OS === "web") {
        await globalThis.navigator.clipboard.writeText(message);
        toastOk("Copied. Paste it into a message.");
      } else {
        await Share.share({ message });
      }
    } catch (e) {
      toastError(e);
    }
  };

  return (
    <Sheet visible title={link.purpose === "invite" ? "Invite link ready" : "Password reset link ready"} onClose={onClose} testID="share-link-sheet"
      footer={<Button testID="share-link-done" label="Done" variant="secondary" onPress={onClose} />}>
      <Text style={styles.lead}>
        Send this link to {name}. It works once and is valid for {valid}.
        {link.emailed ? " We've also emailed it to them." : ""}
      </Text>
      <View style={styles.box}><Text style={styles.url} selectable testID="share-link-url">{link.url}</Text></View>
      <Button testID="share-link-whatsapp" label={phone ? `Send on WhatsApp to ${phone}` : "Send on WhatsApp"} icon="whatsapp" onPress={whatsapp} />
      <Button testID="share-link-copy" label={Platform.OS === "web" ? "Copy message" : "Share…"} variant="secondary" icon="content-copy" onPress={() => void copy()} />
      <Text style={styles.hint}>Only send it to {name}: anyone with the link can set the password.</Text>
    </Sheet>
  );
}

const useStyles = makeStyles((c) => ({
  lead: { fontSize: fontSize.base, color: c.onSurface, lineHeight: 20 },
  box: { backgroundColor: c.surfaceTertiary, borderRadius: radius.md, padding: spacing.md },
  url: { fontSize: fontSize.sm, color: c.onSurfaceTertiary },
  hint: { fontSize: fontSize.sm, color: c.muted },
}));
