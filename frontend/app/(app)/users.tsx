import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { Pressable, Text, View } from "react-native";
import { z } from "zod";

import { AccessLink, api, Counter, Role, ROLE_LABEL, User } from "@/src/api";
import { useAuth } from "@/src/auth";
import { CField, Chips, ErrorBox, Sheet, SwitchRow } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { ShareLinkSheet } from "@/src/components/share-link";
import { Button, EmptyState, RoleBadge, Skeleton } from "@/src/components/ui";
import { canSee } from "@/src/navigation";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

export default function Users() {
  const { user } = useAuth();
  const styles = useStyles();
  const { colors } = useTheme();
  const enabled = canSee(user?.role, "users");
  const q = useQuery({ queryKey: ["users", user?.tenant_id], queryFn: () => api<User[]>("/users"), enabled });
  const counters = useQuery({ queryKey: ["counters"], queryFn: () => api<Counter[]>("/counters"), enabled });
  const [editing, setEditing] = useState<User | "new" | null>(null);
  const [sharing, setSharing] = useState<{ link: AccessLink; name: string; phone: string | null } | null>(null);
  const counterNames = (ids: string[]) => ids.map((id) => counters.data?.find((c) => c.id === id)?.name).filter(Boolean).join(", ");

  return (
    <ScreenShell testID="users-screen" title="Users" subtitle={q.data ? `${q.data.length} staff accounts` : "Staff accounts and roles"} navKey="users"
      refreshing={q.isRefetching} onRefresh={() => void q.refetch()}
      action={<Button testID="users-add-button" label="Add" icon="account-plus-outline" onPress={() => setEditing("new")} />}>
      {q.isLoading ? (
        <View style={styles.card}>{[0, 1, 2, 3].map((i) => <Skeleton key={i} style={{ height: 52, margin: spacing.md }} />)}</View>
      ) : q.isError ? (
        <EmptyState testID="users-error-state" icon="alert-circle-outline" title="Couldn't load users" message={(q.error as Error).message}
          action={<Button testID="users-retry-button" label="Retry" onPress={() => void q.refetch()} />} />
      ) : (
        <View style={styles.card} testID="users-list">
          {q.data?.map((u, i) => (
            <Pressable key={u.id} testID={`users-row-${u.email}`} onPress={() => setEditing(u)}
              style={({ pressed }) => [styles.row, i > 0 && styles.divider, pressed && { backgroundColor: colors.surfaceTertiary }]}>
              <View style={styles.avatar}><Text style={styles.avatarText}>{u.name.charAt(0)}</Text></View>
              <View style={styles.flex}>
                <Text style={[styles.name, u.disabled && { color: colors.muted }]} numberOfLines={1}>
                  {u.name}{u.id === user?.id ? "  (you)" : ""}{u.disabled ? "  · deactivated" : ""}
                </Text>
                <Text style={styles.email} numberOfLines={1}>
                  {u.email}{u.phone ? ` · ${u.phone}` : ""}{u.role === "counter_staff" && u.counter_ids.length ? ` · ${counterNames(u.counter_ids)}` : ""}
                </Text>
                {u.invite_pending ? <Text style={styles.pending} testID={`users-pending-${u.email}`}>Invite sent · hasn&apos;t set a password yet</Text> : null}
              </View>
              <RoleBadge role={u.role} />
            </Pressable>
          ))}
        </View>
      )}
      {editing ? <UserSheet target={editing === "new" ? null : editing} counters={counters.data ?? []} onClose={() => setEditing(null)}
        onLink={(link, u) => { setEditing(null); setSharing({ link, name: u.name, phone: u.phone }); }} /> : null}
      {sharing ? <ShareLinkSheet link={sharing.link} name={sharing.name} phone={sharing.phone} restaurantCode={user?.tenant_slug}
        onClose={() => setSharing(null)} /> : null}
    </ScreenShell>
  );
}

const schema = z.object({
  name: z.string().trim().min(1, "Enter a name").max(120),
  email: z.string().trim().email("Enter a valid email"),
  phone: z.string().trim().refine((v) => !v || /^(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}$/.test(v), "Enter a 10-digit mobile number"),
  how: z.enum(["invite", "password"]),
  password: z.string(),
  role: z.enum(["owner", "admin", "billing", "counter_staff"]),
  counter_ids: z.array(z.string()),
  active: z.boolean(),
});
type Form = z.infer<typeof schema>;

function UserSheet({ target, counters, onClose, onLink }: {
  target: User | null; counters: Counter[]; onClose: () => void; onLink: (link: AccessLink, u: User) => void;
}) {
  const { user } = useAuth();
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const isSelf = target?.id === user?.id;
  const roles: Role[] = user?.role === "owner" ? ["owner", "admin", "billing", "counter_staff"] : ["admin", "billing", "counter_staff"];
  const { control, handleSubmit, watch, formState } = useForm<Form>({
    resolver: zodResolver(schema.refine((v) => !!target || v.how === "invite" || v.password.length >= 8, { path: ["password"], message: "At least 8 characters" })),
    defaultValues: {
      name: target?.name ?? "", email: target?.email ?? "", phone: target?.phone ?? "", how: "invite", password: "",
      role: (target?.role as Form["role"]) ?? "counter_staff",
      counter_ids: target?.counter_ids ?? [], active: !(target?.disabled ?? false),
    },
  });
  const role = watch("role");
  const how = watch("how");
  const [linking, setLinking] = useState(false);
  const canLink = !!target && !isSelf && !target.disabled && (target.role !== "owner" || user?.role === "owner");
  const sendLink = async () => {
    if (!target) return;
    setLinking(true);
    setError(null);
    try {
      onLink(await api<AccessLink>(`/users/${target.id}/access-link`, { method: "POST" }), target);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLinking(false);
    }
  };

  const onSave = handleSubmit(async (v) => {
    setError(null);
    const counter_ids = v.role === "counter_staff" ? v.counter_ids : [];
    try {
      if (target) {
        await api(`/users/${target.id}`, { method: "PATCH", body: { name: v.name, phone: v.phone, ...(isSelf ? {} : { role: v.role, disabled: !v.active }), counter_ids } });
        await qc.invalidateQueries({ queryKey: ["users"] });
        onClose();
      } else {
        const created = await api<User & { link: AccessLink | null }>("/users", { method: "POST", body: {
          name: v.name, email: v.email, phone: v.phone || null, role: v.role, counter_ids, ...(v.how === "password" ? { password: v.password } : {}),
        } });
        await qc.invalidateQueries({ queryKey: ["users"] });
        if (created.link) onLink(created.link, created);
        else onClose();
      }
    } catch (e) {
      setError((e as Error).message);
    }
  });

  return (
    <Sheet visible title={target ? `Edit ${target.name}` : "Add staff"} onClose={onClose} testID="user-sheet"
      footer={<Button testID="user-save-button" label="Save" onPress={onSave} loading={formState.isSubmitting} />}>
      <ErrorBox message={error} testID="user-error" />
      <CField control={control} name="name" label="Name" testID="user-name-input" placeholder="Priya Sharma" />
      {target ? null : (
        <>
          <CField control={control} name="email" label="Email" testID="user-email-input" autoCapitalize="none" keyboardType="email-address" placeholder="priya@restaurant.com" />
          <Controller control={control} name="how" render={({ field }) => (
            <Chips label="How they get in" testIDPrefix="user-how" value={field.value} onChange={field.onChange}
              options={[{ value: "invite", label: "Send an invite link (recommended)" }, { value: "password", label: "Set a temporary password" }]} />
          )} />
          {how === "password" ? (
            <CField control={control} name="password" label="Temporary password" testID="user-password-input" secureTextEntry
              hint="At least 8 characters. They must change it when they first sign in." />
          ) : null}
        </>
      )}
      <CField control={control} name="phone" label="Mobile number (optional)" testID="user-phone-input" keyboardType="phone-pad"
        placeholder="98765 43210" hint="They can sign in with it instead of the email." />
      {isSelf ? null : (
        <Controller control={control} name="role" render={({ field }) => (
          <Chips label="Role" testIDPrefix="user-role" value={field.value} onChange={field.onChange} options={roles.map((r) => ({ value: r, label: ROLE_LABEL[r] }))} />
        )} />
      )}
      {role === "counter_staff" ? (
        <Controller control={control} name="counter_ids" render={({ field }) => (
          <Chips label="Counters this person works" testIDPrefix="user-counter" value={field.value}
            onChange={(id) => field.onChange(field.value.includes(id) ? field.value.filter((x) => x !== id) : [...field.value, id])}
            options={counters.map((c) => ({ value: c.id, label: c.name }))} />
        )} />
      ) : null}
      {canLink ? (
        <Button testID="user-link-button" variant="secondary" icon={target?.invite_pending ? "email-fast-outline" : "lock-reset"}
          label={target?.invite_pending ? "Send the invite link again" : "Send a password reset link"} onPress={() => void sendLink()} loading={linking} />
      ) : null}
      {target && !isSelf ? (
        <Controller control={control} name="active" render={({ field }) => (
          <SwitchRow label="Account active" value={field.value} onChange={field.onChange} testID="user-active-switch" />
        )} />
      ) : null}
    </Sheet>
  );
}

const useStyles = makeStyles((c) => ({
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, overflow: "hidden" },
  row: { minHeight: 64, flexDirection: "row", alignItems: "center", gap: spacing.md, paddingHorizontal: spacing.lg, paddingVertical: spacing.sm },
  divider: { borderTopWidth: 1, borderTopColor: c.divider },
  avatar: { width: 40, height: 40, borderRadius: radius.pill, backgroundColor: c.surfaceTertiary, alignItems: "center", justifyContent: "center" },
  avatarText: { fontSize: fontSize.lg, fontWeight: "700", color: c.onSurfaceTertiary },
  flex: { flex: 1 },
  name: { fontSize: fontSize.lg, fontWeight: "600", color: c.onSurface },
  email: { fontSize: fontSize.sm, color: c.muted },
  pending: { fontSize: fontSize.sm, color: c.warning, fontWeight: "700" },
}));
