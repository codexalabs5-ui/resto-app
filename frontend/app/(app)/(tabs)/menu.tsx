import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Image } from "expo-image";
import * as ImagePicker from "expo-image-picker";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { Pressable, Switch, Text, View } from "react-native";
import { z } from "zod";

import { api, apiUpload, Category, Counter, fileUrl, formatPaise, MenuItem, paiseToInput, parseRupees } from "@/src/api";
import { Icon } from "@/src/components/icon";
import { CField, Chips, Confirm, ErrorBox, Sheet, SwitchRow } from "@/src/components/forms";
import { ScreenShell } from "@/src/components/screen-shell";
import { Button, EmptyState, Skeleton } from "@/src/components/ui";
import { fontSize, makeStyles, radius, spacing, useTheme } from "@/src/theme";

type Tab = "items" | "categories" | "counters";

export default function Menu() {
  const [tab, setTab] = useState<Tab>("items");
  const [editing, setEditing] = useState<MenuItem | Category | Counter | "new" | null>(null);
  const qc = useQueryClient();
  const items = useQuery({ queryKey: ["items"], queryFn: () => api<MenuItem[]>("/menu-items") });
  const cats = useQuery({ queryKey: ["categories"], queryFn: () => api<Category[]>("/categories") });
  const counters = useQuery({ queryKey: ["counters"], queryFn: () => api<Counter[]>("/counters") });
  const styles = useStyles();
  const { colors } = useTheme();

  // MNU-04: optimistic availability toggle.
  const toggle = useMutation({
    mutationFn: (v: { id: string; available: boolean }) => api(`/menu-items/${v.id}`, { method: "PATCH", body: { available: v.available } }),
    onMutate: async (v) => {
      await qc.cancelQueries({ queryKey: ["items"] });
      const prev = qc.getQueryData<MenuItem[]>(["items"]);
      qc.setQueryData<MenuItem[]>(["items"], (old) => old?.map((i) => (i.id === v.id ? { ...i, available: v.available } : i)));
      return { prev };
    },
    onError: (_e, _v, ctx) => ctx?.prev && qc.setQueryData(["items"], ctx.prev),
    onSettled: () => qc.invalidateQueries({ queryKey: ["items"] }),
  });

  const loading = items.isLoading || cats.isLoading || counters.isLoading;
  const counterName = (id: string) => counters.data?.find((c) => c.id === id)?.name ?? "—";
  const refetch = () => Promise.all([items.refetch(), cats.refetch(), counters.refetch()]);

  return (
    <ScreenShell testID="menu-screen" title="Menu" subtitle={`${items.data?.length ?? 0} items`} navKey="menu" inTabs
      refreshing={items.isRefetching} onRefresh={() => void refetch()}
      action={<Button testID="menu-add-button" label="Add" icon="plus" onPress={() => setEditing("new")} />}
      toolbar={<Chips testIDPrefix="menu-tab" value={tab} onChange={setTab}
        options={[{ value: "items", label: "Items" }, { value: "categories", label: "Categories" }, { value: "counters", label: "Counters" }]} />}>
      {loading ? (
        <View style={styles.card}>{[0, 1, 2, 3].map((i) => <Skeleton key={i} style={{ height: 56, margin: spacing.md }} />)}</View>
      ) : items.isError ? (
        <EmptyState testID="menu-error-state" icon="alert-circle-outline" title="Couldn't load the menu" message={(items.error as Error).message}
          action={<Button testID="menu-retry-button" label="Retry" onPress={() => void refetch()} />} />
      ) : tab === "items" ? (
        !items.data?.length ? (
          <EmptyState testID="menu-empty-state" icon="silverware-fork-knife" title="No menu items yet" message="Add counters and categories, then your first dish." />
        ) : (
          (cats.data ?? []).map((cat) => {
            const list = items.data!.filter((i) => i.category_id === cat.id);
            if (!list.length) return null;
            return (
              <View key={cat.id} style={styles.group}>
                <Text style={styles.groupTitle}>{cat.name}</Text>
                <View style={styles.card}>
                  {list.map((item, idx) => (
                    <Pressable key={item.id} testID={`menu-item-row-${item.id}`} onPress={() => setEditing(item)}
                      style={({ pressed }) => [styles.row, idx > 0 && styles.divider, pressed && { backgroundColor: colors.surfaceTertiary }]}>
                      {item.image_url ? (
                        <Image source={{ uri: fileUrl(item.image_url)! }} style={styles.thumb} contentFit="cover" />
                      ) : (
                        <View style={[styles.thumb, styles.thumbEmpty]}><Icon name="food-outline" size={22} color={colors.muted} /></View>
                      )}
                      <View style={styles.flex}>
                        <View style={styles.nameRow}>
                          <View style={[styles.vegMark, { borderColor: item.is_veg ? colors.success : colors.error }]}>
                            <View style={[styles.vegDot, { backgroundColor: item.is_veg ? colors.success : colors.error }]} />
                          </View>
                          <Text style={[styles.name, !item.available && { color: colors.muted }]} numberOfLines={1}>{item.name}</Text>
                        </View>
                        <Text style={styles.meta} numberOfLines={1}>
                          {formatPaise(item.price_paise)} + {item.tax_rate}% GST · {counterName(item.counter_id)}
                        </Text>
                      </View>
                      <Switch testID={`menu-item-available-${item.id}`} value={item.available}
                        onValueChange={(v) => toggle.mutate({ id: item.id, available: v })}
                        trackColor={{ true: colors.brandPrimary, false: colors.surfaceTertiary }} />
                    </Pressable>
                  ))}
                </View>
              </View>
            );
          })
        )
      ) : (
        <View style={styles.card}>
          {(tab === "categories" ? cats.data : counters.data)?.map((row, idx) => (
            <Pressable key={row.id} testID={`menu-${tab}-row-${row.id}`} onPress={() => setEditing(row)}
              style={({ pressed }) => [styles.row, idx > 0 && styles.divider, pressed && { backgroundColor: colors.surfaceTertiary }]}>
              <Text style={[styles.name, styles.flex]}>{row.name}</Text>
              <Text style={styles.meta}>
                {items.data?.filter((i) => (tab === "categories" ? i.category_id : i.counter_id) === row.id).length ?? 0} items
              </Text>
              <Icon name="chevron-right" size={22} color={colors.muted} />
            </Pressable>
          ))}
        </View>
      )}

      {editing && tab === "items" ? (
        <ItemSheet item={editing === "new" ? null : (editing as MenuItem)} categories={cats.data ?? []} counters={counters.data ?? []} onClose={() => setEditing(null)} />
      ) : null}
      {editing && tab !== "items" ? (
        <NameSheet kind={tab} row={editing === "new" ? null : (editing as Category | Counter)} onClose={() => setEditing(null)} />
      ) : null}
    </ScreenShell>
  );
}

const itemSchema = z.object({
  name: z.string().trim().min(1, "Enter a name").max(80),
  description: z.string().max(300),
  price: z.string().refine((v) => parseRupees(v) !== null, "Enter a price like 280 or 280.50"),
  tax_rate: z.union([z.literal(5), z.literal(18)]),
  is_veg: z.boolean(),
  available: z.boolean(),
  category_id: z.string().min(1, "Pick a category"),
  counter_id: z.string().min(1, "Pick a counter"),
  image_key: z.string().nullable(),
});
type ItemForm = z.infer<typeof itemSchema>;

function ItemSheet({ item, categories, counters, onClose }: { item: MenuItem | null; categories: Category[]; counters: Counter[]; onClose: () => void }) {
  const qc = useQueryClient();
  const styles = useStyles();
  const { colors } = useTheme();
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(fileUrl(item?.image_url));
  const [uploading, setUploading] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const { control, handleSubmit, setValue, formState } = useForm<ItemForm>({
    resolver: zodResolver(itemSchema),
    defaultValues: {
      name: item?.name ?? "", description: item?.description ?? "", price: item ? paiseToInput(item.price_paise) : "",
      tax_rate: item?.tax_rate ?? 5, is_veg: item?.is_veg ?? true, available: item?.available ?? true,
      category_id: item?.category_id ?? categories[0]?.id ?? "", counter_id: item?.counter_id ?? counters[0]?.id ?? "", image_key: item?.image_key ?? null,
    },
  });
  const done = () => { void qc.invalidateQueries({ queryKey: ["items"] }); onClose(); };

  const pickImage = async () => {
    const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ["images"], quality: 0.8 });
    if (res.canceled) return;
    const a = res.assets[0];
    setUploading(true);
    setError(null);
    try {
      const up = await apiUpload({ uri: a.uri, name: a.fileName ?? "photo.jpg", mimeType: a.mimeType ?? "image/jpeg" });
      setValue("image_key", up.key);
      setPreview(fileUrl(up.url));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  };

  const onSave = handleSubmit(async (v) => {
    setError(null);
    const body = { ...v, price: undefined, price_paise: parseRupees(v.price)! };
    try {
      await api(item ? `/menu-items/${item.id}` : "/menu-items", { method: item ? "PATCH" : "POST", body });
      done();
    } catch (e) {
      setError((e as Error).message);
    }
  });

  const remove = async () => {
    try {
      await api(`/menu-items/${item!.id}`, { method: "DELETE" });
      done();
    } catch (e) {
      setError((e as Error).message);
      setConfirm(false);
    }
  };

  return (
    <Sheet visible title={item ? "Edit item" : "New item"} onClose={onClose} testID="item-sheet"
      footer={<View style={styles.footer}>
        {item ? <Button testID="item-delete-button" label="Delete" variant="secondary" icon="trash-can-outline" onPress={() => setConfirm(true)} /> : null}
        <View style={styles.flex}><Button testID="item-save-button" label="Save" onPress={onSave} loading={formState.isSubmitting} /></View>
      </View>}>
      <ErrorBox message={error} testID="item-error" />
      <Pressable testID="item-image-button" onPress={() => void pickImage()} style={styles.imagePick}>
        {preview ? <Image source={{ uri: preview }} style={styles.imagePreview} contentFit="cover" /> : (
          <View style={styles.imageEmpty}><Icon name="camera-plus-outline" size={28} color={colors.muted} />
            <Text style={styles.meta}>{uploading ? "Uploading…" : "Add photo (PNG, JPG, WebP · max 2 MB)"}</Text></View>
        )}
      </Pressable>
      <CField control={control} name="name" label="Name" testID="item-name-input" placeholder="Paneer Tikka" />
      <CField control={control} name="description" label="Description" testID="item-description-input" placeholder="Optional" multiline />
      <CField control={control} name="price" label="Price before tax (₹)" testID="item-price-input" keyboardType="decimal-pad" placeholder="280.00" />
      <Controller control={control} name="tax_rate" render={({ field }) => (
        <Chips label="GST" testIDPrefix="item-tax" value={field.value} onChange={field.onChange} options={[{ value: 5, label: "5%" }, { value: 18, label: "18%" }]} />
      )} />
      <Controller control={control} name="category_id" render={({ field, fieldState }) => (
        <Chips label="Category" testIDPrefix="item-category" value={field.value} onChange={field.onChange} error={fieldState.error?.message}
          options={categories.map((c) => ({ value: c.id, label: c.name }))} />
      )} />
      <Controller control={control} name="counter_id" render={({ field, fieldState }) => (
        <Chips label="Counter (where the ticket goes)" testIDPrefix="item-counter" value={field.value} onChange={field.onChange} error={fieldState.error?.message}
          options={counters.map((c) => ({ value: c.id, label: c.name }))} />
      )} />
      <Controller control={control} name="is_veg" render={({ field }) => (
        <Chips label="Type" testIDPrefix="item-veg" value={field.value ? "veg" : "nonveg"} onChange={(v) => field.onChange(v === "veg")}
          options={[{ value: "veg", label: "Veg", color: colors.success }, { value: "nonveg", label: "Non-veg", color: colors.error }]} />
      )} />
      <Controller control={control} name="available" render={({ field }) => (
        <SwitchRow label="Available to order" value={field.value} onChange={field.onChange} testID="item-available-switch" />
      )} />
      <Confirm visible={confirm} testID="item-delete-confirm" title="Delete item?" message={`"${item?.name}" will be removed from the menu.`}
        confirmLabel="Delete" onConfirm={() => void remove()} onClose={() => setConfirm(false)} />
    </Sheet>
  );
}

const nameSchema = z.object({ name: z.string().trim().min(1, "Enter a name").max(80) });

function NameSheet({ kind, row, onClose }: { kind: "categories" | "counters"; row: Category | Counter | null; onClose: () => void }) {
  const qc = useQueryClient();
  const styles = useStyles();
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const label = kind === "categories" ? "category" : "counter";
  const { control, handleSubmit, formState } = useForm<{ name: string }>({ resolver: zodResolver(nameSchema), defaultValues: { name: row?.name ?? "" } });
  const done = () => { void qc.invalidateQueries({ queryKey: [kind] }); onClose(); };
  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try { await fn(); done(); } catch (e) { setError((e as Error).message); setConfirm(false); }
  };
  const onSave = handleSubmit((v) => run(() => api(row ? `/${kind}/${row.id}` : `/${kind}`, { method: row ? "PATCH" : "POST", body: v })));
  return (
    <Sheet visible title={row ? `Edit ${label}` : `New ${label}`} onClose={onClose} testID={`${label}-sheet`}
      footer={<View style={styles.footer}>
        {row ? <Button testID={`${label}-delete-button`} label="Delete" variant="secondary" icon="trash-can-outline" onPress={() => setConfirm(true)} /> : null}
        <View style={styles.flex}><Button testID={`${label}-save-button`} label="Save" onPress={onSave} loading={formState.isSubmitting} /></View>
      </View>}>
      <ErrorBox message={error} testID={`${label}-error`} />
      <CField control={control} name="name" label="Name" testID={`${label}-name-input`} placeholder={kind === "counters" ? "Bar" : "Starters"} />
      <Confirm visible={confirm} testID={`${label}-delete-confirm`} title={`Delete ${label}?`} message={`"${row?.name}" will be deleted. This only works when no items use it.`}
        confirmLabel="Delete" onConfirm={() => void run(() => api(`/${kind}/${row!.id}`, { method: "DELETE" }))} onClose={() => setConfirm(false)} />
    </Sheet>
  );
}

const useStyles = makeStyles((c) => ({
  group: { gap: spacing.sm },
  groupTitle: { fontSize: fontSize.sm, fontWeight: "700", color: c.muted, textTransform: "uppercase" },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, overflow: "hidden" },
  row: { minHeight: 64, flexDirection: "row", alignItems: "center", gap: spacing.md, paddingHorizontal: spacing.lg, paddingVertical: spacing.sm },
  divider: { borderTopWidth: 1, borderTopColor: c.divider },
  thumb: { width: 44, height: 44, borderRadius: radius.sm },
  thumbEmpty: { backgroundColor: c.surfaceTertiary, alignItems: "center", justifyContent: "center" },
  flex: { flex: 1 },
  nameRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  vegMark: { width: 14, height: 14, borderWidth: 1.5, borderRadius: 2, alignItems: "center", justifyContent: "center" },
  vegDot: { width: 6, height: 6, borderRadius: 3 },
  name: { fontSize: fontSize.lg, fontWeight: "600", color: c.onSurface, flexShrink: 1 },
  meta: { fontSize: fontSize.sm, color: c.muted },
  footer: { flexDirection: "row", gap: spacing.md },
  imagePick: { height: 140, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, borderStyle: "dashed", overflow: "hidden" },
  imagePreview: { width: "100%", height: "100%" },
  imageEmpty: { flex: 1, alignItems: "center", justifyContent: "center", gap: spacing.sm },
}));
