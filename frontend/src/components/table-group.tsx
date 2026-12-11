import { useState } from "react";
import { Pressable, Text, TextInput, View } from "react-native";

import { api } from "@/src/api";
import { Confirm, ErrorBox } from "@/src/components/forms";
import { Button } from "@/src/components/ui";
import { useChime } from "@/src/live";
import type { Member, TableState } from "@/src/orders";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

export type GroupCtx = { params: string; headers: Record<string, string>; state: TableState; refresh: () => void; saveToken: (t?: string | null) => void };
type Ctx = GroupCtx;

// Host: live join requests (with a chime), the 4-digit join code, and (optionally) the member list.
export function HostPanel({ ctx, showMembers }: { ctx: Ctx; showMembers?: boolean }) {
  const styles = useStyles();
  const host = ctx.state.host!;
  const [code, setCode] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Member | null>(null);
  useChime(host.pending.map((m) => m.id));
  const act = async (m: Member, action: "approve" | "decline" | "remove") => {
    setError(null);
    try {
      await api(`/public/members/${m.id}/${action}?${ctx.params}`, { method: "POST", headers: ctx.headers });
    } catch (e) {
      setError((e as Error).message);
    }
    ctx.refresh();
  };
  const showCode = async () => {
    setError(null);
    try {
      setCode((await api<{ code: string }>(`/public/join-code?${ctx.params}`, { method: "POST", headers: ctx.headers })).code);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const table = ctx.state.table.number;
  return (
    <View style={styles.panel} testID="host-panel">
      <ErrorBox message={error} testID="host-panel-error" />
      {host.pending.map((m) => (
        <View key={m.id} style={styles.request} testID={`host-request-${m.id}`}>
          <Text style={styles.requestText}><Text style={styles.bold}>{m.name}</Text> wants to order at Table {table}</Text>
          <View style={styles.row}>
            <Pressable testID={`host-request-${m.id}-approve`} onPress={() => void act(m, "approve")} style={[styles.btn, styles.primary]}>
              <Text style={styles.primaryText}>Approve</Text>
            </Pressable>
            <Pressable testID={`host-request-${m.id}-decline`} onPress={() => void act(m, "decline")} style={styles.btn}>
              <Text style={styles.btnText}>Decline</Text>
            </Pressable>
          </View>
        </View>
      ))}
      <View style={styles.row}>
        {code ? (
          <Text style={styles.code} testID="host-join-code">Join code: <Text style={styles.bold}>{code}</Text> · valid 10 min</Text>
        ) : (
          <Text style={styles.muted}>You are hosting Table {table}. Friends can join with a code.</Text>
        )}
        <Pressable testID="host-show-code-button" onPress={() => void showCode()} style={styles.btn}>
          <Text style={styles.btnText}>{code ? "New code" : "Show join code"}</Text>
        </Pressable>
      </View>
      {showMembers && host.members.length ? (
        <View style={styles.members}>
          {host.members.map((m) => (
            <View key={m.id} style={styles.row} testID={`host-member-${m.id}`}>
              <Text style={styles.memberName}>{m.name} <Text style={styles.muted}>· {m.status.toLowerCase()}</Text></Text>
              {m.status === "APPROVED" ? (
                <Pressable testID={`host-member-${m.id}-remove`} onPress={() => setRemoving(m)} style={styles.btn}>
                  <Text style={styles.btnText}>Remove</Text>
                </Pressable>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}
      <Confirm visible={!!removing} testID="host-remove-confirm" title={`Remove ${removing?.name} from the table?`}
        message="They can't order here any more. Their orders so far stay on the bill under their name."
        confirmLabel="Remove" onConfirm={() => { if (removing) void act(removing, "remove"); setRemoving(null); }} onClose={() => setRemoving(null)} />
    </View>
  );
}

// Another device at a hosted table: ask to join, wait (or enter the host's code), or see why it can't order.
export function GuestGate({ ctx }: { ctx: Ctx }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { state } = ctx;
  const run = async (fn: () => Promise<void>) => {
    setError(null);
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      ctx.refresh();
    }
  };
  if (state.blocked === "declined" || state.blocked === "removed") {
    return (
      <View style={styles.panel} testID="guest-blocked">
        <Text style={styles.requestText}>
          {state.blocked === "declined" ? "The host declined your request." : "You were removed from this table."} Please ask the staff for help.
        </Text>
      </View>
    );
  }
  if (state.blocked === "pending") {
    return (
      <View style={styles.panel} testID="guest-pending">
        <Text style={styles.requestText}>Waiting for <Text style={styles.bold}>{state.host_name}</Text> to let you order at Table {state.table.number}. You can keep adding to your cart.</Text>
        {state.me?.code_locked ? (
          <Text style={styles.muted}>Too many wrong codes. The host or staff can still approve you.</Text>
        ) : (
          <View style={styles.row}>
            <TextInput testID="guest-code-input" value={code} onChangeText={(v) => setCode(v.replace(/\D/g, "").slice(0, 4))} placeholder="4-digit code"
              placeholderTextColor={colors.muted} keyboardType="number-pad" style={styles.input} />
            <Pressable testID="guest-code-submit" disabled={code.length !== 4 || busy} style={[styles.btn, code.length !== 4 && styles.disabled]}
              onPress={() => void run(async () => {
                await api(`/public/join/code?${ctx.params}`, { method: "POST", headers: ctx.headers, body: { code } });
              })}>
              <Text style={styles.btnText}>Use code</Text>
            </Pressable>
          </View>
        )}
        <ErrorBox message={error} testID="guest-error" />
      </View>
    );
  }
  return (
    <View style={styles.panel} testID="guest-join">
      <Text style={styles.requestText}><Text style={styles.bold}>{state.host_name}</Text> is hosting Table {state.table.number}. Ask to join to order on the same bill.</Text>
      <View style={styles.row}>
        <TextInput testID="guest-name-input" value={name} onChangeText={(v) => setName(v.slice(0, 30))} placeholder="Your name"
          placeholderTextColor={colors.muted} style={styles.input} />
      </View>
      <Button testID="guest-join-button" label={`Join Table ${state.table.number}`} loading={busy} onPress={() => {
        if (!name.trim()) return setError("Please enter your name.");
        void run(async () => {
          const r = await api<{ device_token: string | null }>(`/public/join?${ctx.params}`, { method: "POST", headers: ctx.headers, body: { name: name.trim() } });
          ctx.saveToken(r.device_token);
        });
      }} />
      <ErrorBox message={error} testID="guest-error" />
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  panel: { gap: spacing.sm, padding: spacing.lg, backgroundColor: c.brandTertiary, borderBottomWidth: 1, borderBottomColor: c.border },
  request: { gap: spacing.sm, padding: spacing.md, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.brandPrimary },
  requestText: { fontSize: fontSize.base, color: c.onSurface, lineHeight: 20 },
  bold: { fontWeight: "800" },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.sm, flexWrap: "wrap" },
  btn: { minHeight: 44, paddingHorizontal: spacing.lg, borderRadius: radius.md, borderWidth: 1, borderColor: c.brandPrimary, alignItems: "center", justifyContent: "center", backgroundColor: c.surfaceSecondary },
  primary: { backgroundColor: c.brandPrimary },
  primaryText: { color: c.onBrandPrimary, fontWeight: "800", fontSize: fontSize.base },
  btnText: { color: c.brandPrimary, fontWeight: "700", fontSize: fontSize.base },
  disabled: { opacity: 0.5 },
  code: { flex: 1, fontSize: fontSize.base, color: c.onSurface },
  muted: { flex: 1, fontSize: fontSize.sm, color: c.muted },
  members: { gap: spacing.xs, paddingTop: spacing.sm, borderTopWidth: 1, borderTopColor: c.divider },
  memberName: { flex: 1, fontSize: fontSize.base, color: c.onSurface },
  input: { flex: 1, minWidth: 140, height: 44, paddingHorizontal: spacing.md, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, backgroundColor: c.surfaceSecondary, color: c.onSurface, fontSize: fontSize.lg },
}));
