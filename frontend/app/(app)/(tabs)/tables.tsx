import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Switch, Text, View } from "react-native";
import { z } from "zod";

import { api, downloadFile, TableRow } from "@/src/api";
import { useAuth } from "@/src/auth";
import { CField, Confirm, ErrorBox, Sheet, SmallButton } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button, EmptyState, Skeleton } from "@/src/components/ui";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

export default function Tables() {
  const { user } = useAuth();
  const canEdit = user?.role === "owner" || user?.role === "admin";
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["tables"], queryFn: () => api<TableRow[]>("/tables") });
  const [editing, setEditing] = useState<TableRow | "new" | null>(null);
  const [rotating, setRotating] = useState<TableRow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const styles = useStyles();
  const { colors } = useTheme();

  const patch = useMutation({
    mutationFn: (v: { id: string; active: boolean }) => api(`/tables/${v.id}`, { method: "PATCH", body: { active: v.active } }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["tables"] }),
  });
  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    setBusy(true);
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const rotate = () => run(async () => {
    await api(`/tables/${rotating!.id}/rotate-token`, { method: "POST" });
    setRotating(null);
    await qc.invalidateQueries({ queryKey: ["tables"] });
  });

  return (
    <ScreenShell testID="tables-screen" title="Tables & QR" subtitle={`${q.data?.length ?? 0} tables`} navKey="tables" inTabs
      refreshing={q.isRefetching} onRefresh={() => void q.refetch()}
      action={<View style={styles.actions}>
        <Button testID="tables-pdf-button" label="QR sheet" icon="file-pdf-box" variant="secondary" loading={busy}
          onPress={() => void run(() => downloadFile("/tables/qr-sheet.pdf", `${user?.tenant_slug}-table-qr-codes.pdf`))} />
        {canEdit ? <Button testID="tables-add-button" label="Add" icon="plus" onPress={() => setEditing("new")} /> : null}
      </View>}>
      <ErrorBox message={error} testID="tables-error" />
      {q.isLoading ? (
        <View style={styles.card}>{[0, 1, 2].map((i) => <Skeleton key={i} style={{ height: 64, margin: spacing.md }} />)}</View>
      ) : !q.data?.length ? (
        <EmptyState testID="tables-empty-state" icon="table-chair" title="No tables yet" message="Add a table to get its QR code." />
      ) : (
        <View style={styles.card} testID="tables-list">
          {q.data.map((t, idx) => (
            <View key={t.id} style={[styles.row, idx > 0 && styles.divider]} testID={`table-row-${t.number}`}>
              <View style={styles.flex}>
                <Text style={[styles.name, !t.active && { color: colors.muted }]}>Table {t.number}{t.name ? ` · ${t.name}` : ""}</Text>
                <Text style={styles.url} numberOfLines={1} selectable>{t.qr_url}</Text>
                <View style={styles.buttons}>
                  <SmallButton testID={`table-qr-download-${t.number}`} label="QR" icon="qrcode" onPress={() => void run(() => downloadFile(`/tables/${t.id}/qr.png`, `table-${t.number}-qr.png`))} />
                  {canEdit ? <SmallButton testID={`table-edit-${t.number}`} label="Edit" icon="pencil-outline" onPress={() => setEditing(t)} /> : null}
                  {canEdit ? <SmallButton testID={`table-rotate-${t.number}`} label="New QR" icon="refresh" tone="danger" onPress={() => setRotating(t)} /> : null}
                </View>
              </View>
              {canEdit ? <Switch testID={`table-active-${t.number}`} value={t.active} onValueChange={(v) => patch.mutate({ id: t.id, active: v })}
                trackColor={{ true: colors.brandPrimary, false: colors.surfaceTertiary }} /> : null}
            </View>
          ))}
        </View>
      )}
      {editing ? <TableSheet table={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
      <Confirm visible={!!rotating} testID="table-rotate-confirm" title={`New QR for table ${rotating?.number}?`}
        message="The printed QR code on this table stops working immediately. Print and place the new code."
        confirmLabel="Replace QR" loading={busy} onConfirm={() => void rotate()} onClose={() => setRotating(null)} />
    </ScreenShell>
  );
}

const schema = z.object({
  number: z.string().regex(/^\d{1,4}$/, "Enter a table number"),
  name: z.string().max(40),
});

function TableSheet({ table, onClose }: { table: TableRow | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const { control, handleSubmit, formState } = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { number: table ? String(table.number) : "", name: table?.name ?? "" },
  });
  const onSave = handleSubmit(async (v) => {
    setError(null);
    try {
      const body = { number: Number(v.number), name: v.name.trim() || null };
      await api(table ? `/tables/${table.id}` : "/tables", { method: table ? "PATCH" : "POST", body });
      await qc.invalidateQueries({ queryKey: ["tables"] });
      onClose();
    } catch (e) {
      setError((e as Error).message);
    }
  });
  return (
    <Sheet visible title={table ? `Edit table ${table.number}` : "New table"} onClose={onClose} testID="table-sheet"
      footer={<Button testID="table-save-button" label="Save" onPress={onSave} loading={formState.isSubmitting} />}>
      <ErrorBox message={error} testID="table-sheet-error" />
      <CField control={control} name="number" label="Table number" testID="table-number-input" keyboardType="number-pad" placeholder="9" />
      <CField control={control} name="name" label="Name (optional)" testID="table-name-input" placeholder="Patio" />
    </Sheet>
  );
}

const useStyles = makeStyles((c) => ({
  actions: { flexDirection: "row", gap: spacing.sm },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, overflow: "hidden" },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.md, paddingHorizontal: spacing.lg, paddingVertical: spacing.md },
  divider: { borderTopWidth: 1, borderTopColor: c.divider },
  flex: { flex: 1, gap: spacing.xs },
  name: { fontSize: fontSize.lg, fontWeight: "700", color: c.onSurface },
  url: { fontSize: fontSize.sm, color: c.muted },
  buttons: { flexDirection: "row", flexWrap: "wrap", marginLeft: -spacing.md },
}));
