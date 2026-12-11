import { useQuery } from "@tanstack/react-query";
import { Image } from "expo-image";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Linking, Platform, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api, ApiError, fileUrl, formatPaise } from "@/src/api";
import { CustomerError, CustomerHeader } from "@/src/components/customer";
import { Chips, ErrorBox, Sheet } from "@/src/components/forms";
import { Icon } from "@/src/components/icon";
import { VegMark } from "@/src/components/order-bits";
import { GroupCtx, GuestGate, HostPanel } from "@/src/components/table-group";
import { Button, Skeleton } from "@/src/components/ui";
import { toastError, toastOk } from "@/src/toast";
import { currentLocation, useTable } from "@/src/customer-table";
import { lineTotals, Order, PaymentBrief, PublicItem, PublicMenu } from "@/src/orders";
import { fontSize, makeStyles, radius, setBrand, spacing, useTheme } from "@/src/theme";

type CartLine = { qty: number; note: string };
type Cart = Record<string, CartLine>;
const newKey = () => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`).replace(/[^A-Za-z0-9_-]/g, "");

// CUS-01..06: public QR menu at /r/<slug>?t=<token>. Works in any phone browser, no login.
export default function CustomerMenu() {
  const { slug, t } = useLocalSearchParams<{ slug: string; t?: string }>();
  const router = useRouter();
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const params = `slug=${encodeURIComponent(slug ?? "")}&t=${encodeURIComponent(t ?? "")}`;
  const menu = useQuery({
    queryKey: ["public", "menu", slug, t],
    queryFn: () => api<PublicMenu>(`/public/menu?${params}`),
    retry: (n, e) => !(e instanceof ApiError && e.status === 404) && n < 2,
  });
  const [search, setSearch] = useState("");
  const [vegOnly, setVegOnly] = useState(false);
  const [category, setCategory] = useState<string | null>(null);
  const [cart, setCart] = useState<Cart>({});
  const [cartOpen, setCartOpen] = useState(false);
  const tbl = useTable(slug, t);
  const st = tbl.state.data;
  const ctx: GroupCtx | null = st ? { params: tbl.params, headers: tbl.headers, state: st, refresh: tbl.refresh, saveToken: tbl.saveToken } : null;

  useEffect(() => {
    if (menu.data) setBrand(menu.data.restaurant.theme);
  }, [menu.data]);

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (menu.data?.items ?? []).filter(
      (i) => (!vegOnly || i.is_veg) && (!category || i.category_id === category) && (!q || `${i.name} ${i.description}`.toLowerCase().includes(q)),
    );
  }, [menu.data, search, vegOnly, category]);

  const setQty = (id: string, qty: number) =>
    setCart((c) => {
      const next = { ...c };
      if (qty <= 0) delete next[id];
      else next[id] = { note: c[id]?.note ?? "", qty: Math.min(qty, 20) };
      return next;
    });

  const byId = useMemo(() => new Map((menu.data?.items ?? []).map((i) => [i.id, i])), [menu.data]);
  const totals = Object.entries(cart).reduce(
    (acc, [id, l]) => {
      const it = byId.get(id);
      if (!it) return acc;
      const lt = lineTotals(it.price_paise, l.qty, it.tax_rate);
      return { count: acc.count + l.qty, subtotal: acc.subtotal + lt.subtotal, tax: acc.tax + lt.tax, total: acc.total + lt.total };
    },
    { count: 0, subtotal: 0, tax: 0, total: 0 },
  );

  if (!slug || !t) return <CustomerError message="This table link is missing its code. Please scan the QR code on your table again." />;
  if (menu.isLoading) return (
    <View style={[styles.root, styles.list]} testID="customer-loading">
      <Skeleton style={{ height: 64 }} />
      {[0, 1, 2, 3].map((i) => <Skeleton key={i} style={{ height: 96 }} />)}
    </View>
  );
  if (menu.isError) return <CustomerError message={(menu.error as Error).message} />;
  const data = menu.data!;
  const goOrders = () => router.push(`/r/${slug}/orders?t=${encodeURIComponent(t)}` as never);
  const cardStyle = data.restaurant.theme.layout.menu_card; // theme layout variant: list | grid | compact

  return (
    <View style={styles.root} testID="customer-menu-screen">
      <CustomerHeader menu={data} right={
        <Pressable testID="customer-my-orders-button" onPress={goOrders} style={styles.ordersBtn} hitSlop={6}>
          <Icon name="receipt-text-outline" size={22} color={colors.brandPrimary} />
          <Text style={styles.ordersBtnText}>My orders</Text>
        </Pressable>
      } />
      {ctx?.state.host ? <HostPanel ctx={ctx} /> : ctx?.state.blocked && ctx.state.blocked !== "join_required" ? <GuestGate ctx={ctx} /> : null}
      <View style={styles.filters}>
        <View style={styles.search}>
          <Icon name="magnify" size={20} color={colors.muted} />
          <TextInput testID="customer-search-input" value={search} onChangeText={setSearch} placeholder="Search dishes"
            placeholderTextColor={colors.muted} style={styles.searchInput} />
          {search ? <Pressable onPress={() => setSearch("")} hitSlop={8} testID="customer-search-clear"><Icon name="close-circle" size={18} color={colors.muted} /></Pressable> : null}
        </View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
          <Chip testID="customer-filter-veg" label="Veg only" active={vegOnly} onPress={() => setVegOnly((v) => !v)} dot={colors.success} />
          <Chip testID="customer-category-all" label="All" active={!category} onPress={() => setCategory(null)} />
          {data.categories.map((c) => (
            <Chip key={c.id} testID={`customer-category-${c.id}`} label={c.name} active={category === c.id} onPress={() => setCategory(category === c.id ? null : c.id)} />
          ))}
        </ScrollView>
      </View>

      <ScrollView style={styles.flex} contentContainerStyle={styles.list} keyboardShouldPersistTaps="handled">
        {!items.length ? (
          <Text style={styles.empty} testID="customer-no-results">No dishes match. Try another search or filter.</Text>
        ) : (
          data.categories.map((cat) => {
            const list = items.filter((i) => i.category_id === cat.id);
            if (!list.length) return null;
            return (
              <View key={cat.id} style={styles.group}>
                <Text style={styles.groupTitle}>{cat.name}</Text>
                <View style={cardStyle === "grid" ? styles.gridWrap : styles.group}>
                  {list.map((i) => <ItemCard key={i.id} item={i} variant={cardStyle} qty={cart[i.id]?.qty ?? 0} onQty={(q) => setQty(i.id, q)} />)}
                </View>
              </View>
            );
          })
        )}
      </ScrollView>

      {totals.count ? (
        <View style={[styles.bar, { paddingBottom: insets.bottom + spacing.md }]}>
          <Pressable testID="customer-view-cart-button" onPress={() => setCartOpen(true)} style={styles.barBtn}>
            <Text style={styles.barCount}>{totals.count} item{totals.count > 1 ? "s" : ""}</Text>
            <Text style={styles.barText}>View cart · {formatPaise(totals.total)}</Text>
          </Pressable>
        </View>
      ) : null}

      <CartSheet visible={cartOpen} onClose={() => setCartOpen(false)} cart={cart} setCart={setCart} byId={byId} totals={totals}
        ctx={ctx} options={data.restaurant.payment_options} onPlaced={() => { setCart({}); setCartOpen(false); goOrders(); }} />
    </View>
  );
}

function Chip({ label, active, onPress, testID, dot }: { label: string; active: boolean; onPress: () => void; testID: string; dot?: string }) {
  const styles = useStyles();
  return (
    <Pressable testID={testID} onPress={onPress} style={[styles.chip, active && styles.chipActive]}>
      {dot ? <View style={[styles.dot, { backgroundColor: dot }]} /> : null}
      <Text style={[styles.chipText, active && styles.chipTextActive]}>{label}</Text>
    </Pressable>
  );
}

function Stepper({ qty, onQty, testID }: { qty: number; onQty: (q: number) => void; testID: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={styles.stepper}>
      <Pressable testID={`${testID}-minus`} onPress={() => onQty(qty - 1)} style={styles.stepBtn} hitSlop={4}><Icon name="minus" size={20} color={colors.onBrandPrimary} /></Pressable>
      <Text style={styles.stepQty} testID={`${testID}-qty`}>{qty}</Text>
      <Pressable testID={`${testID}-plus`} onPress={() => onQty(qty + 1)} style={styles.stepBtn} hitSlop={4}><Icon name="plus" size={20} color={colors.onBrandPrimary} /></Pressable>
    </View>
  );
}

function ItemCard({ item, qty, onQty, variant }: { item: PublicItem; qty: number; onQty: (q: number) => void; variant: "list" | "grid" | "compact" }) {
  const styles = useStyles();
  const compact = variant === "compact";
  return (
    <View style={[styles.card, variant === "grid" && styles.gridCard, compact && styles.compactCard, !item.available && styles.soldOut]} testID={`customer-item-${item.id}`}>
      <View style={variant === "grid" ? undefined : styles.flex}>
        <View style={styles.nameRow}>
          <VegMark veg={item.is_veg} />
          <Text style={styles.itemName}>{item.name}</Text>
        </View>
        {item.description && !compact ? <Text style={styles.desc} numberOfLines={2}>{item.description}</Text> : null}
        <Text style={styles.price}>{formatPaise(item.price_with_tax_paise)} <Text style={styles.incl}>incl. {item.tax_rate}% GST</Text></Text>
      </View>
      <View style={styles.side}>
        {item.image_url && !compact ? <Image source={{ uri: fileUrl(item.image_url)! }} style={styles.photo} contentFit="cover" /> : null}
        {!item.available ? (
          <Text style={styles.soldOutText}>Sold out</Text>
        ) : qty ? (
          <Stepper qty={qty} onQty={onQty} testID={`customer-item-${item.id}-stepper`} />
        ) : (
          <Pressable testID={`customer-item-${item.id}-add`} onPress={() => onQty(1)} style={styles.addBtn}>
            <Text style={styles.addText}>Add</Text>
          </Pressable>
        )}
      </View>
    </View>
  );
}

function goToPayment(url: string) {
  if (Platform.OS === "web") globalThis.location?.assign(url);
  else void Linking.openURL(url);
}

function CartSheet({ visible, onClose, cart, setCart, byId, totals, ctx, options, onPlaced }: {
  visible: boolean; onClose: () => void; cart: Cart; setCart: React.Dispatch<React.SetStateAction<Cart>>; byId: Map<string, PublicItem>;
  totals: { count: number; subtotal: number; tax: number; total: number }; ctx: GroupCtx | null; options: ("UPI_NOW" | "PAY_LATER")[]; onPlaced: (o: Order) => void;
}) {
  const [method, setMethod] = useState(options[0]); // only the restaurant's enabled options are shown
  const payNow = method === "UPI_NOW";
  const styles = useStyles();
  const { colors } = useTheme();
  const [error, setError] = useState<string | null>(null);
  const [placing, setPlacing] = useState(false);
  const [name, setName] = useState("");
  const [locBlocked, setLocBlocked] = useState(false);
  const st = ctx?.state;
  // One key per checkout attempt: retries after a network error reuse it, so the order is placed once.
  const [idemKey, setIdemKey] = useState(newKey);
  const lines = Object.entries(cart).filter(([id]) => byId.has(id));
  const update = (id: string, patch: Partial<CartLine>) =>
    setCart((c) => {
      const next = { ...c, [id]: { ...c[id], ...patch } };
      if (next[id].qty <= 0) delete next[id];
      return next;
    });

  const place = async () => {
    if (!ctx || !st) return;
    if (st.needs_name && !name.trim()) return setError("Please enter your name.");
    setError(null);
    setPlacing(true);
    try {
      const loc = st.needs_location ? await currentLocation() : { coords: null, blocked: false };
      setLocBlocked(loc.blocked);
      const location = loc.coords; // null = denied/unavailable: staff will confirm
      const order = await api<Order & { device_token: string; payment: PaymentBrief | null }>(`/public/orders?${ctx.params}`, {
        method: "POST",
        headers: ctx.headers,
        body: {
          idempotency_key: idemKey,
          items: lines.map(([item_id, l]) => ({ item_id, qty: l.qty, note: l.note.trim() })),
          ...(st.needs_name ? { name: name.trim() } : {}),
          ...(location ? { location } : {}),
          pay_first: payNow,
        },
      });
      ctx.saveToken(order.device_token);
      setIdemKey(newKey());
      if (order.payment) return goToPayment(order.payment.redirect_url); // UPI: the order waits until payment is confirmed
      toastOk(order.state === "RELEASED" ? `Order #${order.number} sent to the kitchen` : `Order #${order.number} placed. Waiting for staff to confirm.`);
      ctx.refresh();
      onPlaced(order);
    } catch (e) {
      // A rejected order (sold out, changed menu) was not created; start a fresh key for the corrected cart.
      if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 429) setIdemKey(newKey());
      setError((e as Error).message);
      toastError(e);
    } finally {
      setPlacing(false);
    }
  };

  return (
    <Sheet visible={visible} title="Your order" onClose={onClose} testID="customer-cart-sheet"
      footer={st && !st.can_order ? (
        st.blocked === "join_required" && ctx ? <GuestGate ctx={ctx} /> : <Text style={styles.desc} testID="customer-cart-blocked">
          {st.blocked === "pending" ? `Waiting for ${st.host_name} to let you order.` : "You can't order at this table. Please ask the staff."}</Text>
      ) : (
        <View style={styles.footer}>
          {st?.needs_location ? (
            <Text style={styles.payNote} testID="customer-location-note">We check your location once to confirm you&apos;re at the restaurant. It isn&apos;t stored.</Text>
          ) : null}
          {options.length > 1 ? (
            <Chips testIDPrefix="customer-pay-method" value={method} onChange={setMethod}
              options={[{ value: "UPI_NOW", label: "Pay now (UPI)" }, { value: "PAY_LATER", label: "Pay at the end" }]} />
          ) : null}
          <Button testID="customer-place-order-button" label={`${payNow ? "Pay with UPI" : "Place order"} · ${formatPaise(totals.total)}`} onPress={() => void place()} loading={placing} />
        </View>
      )}>
      <ErrorBox message={error} testID="customer-cart-error" />
      {locBlocked ? (
        <Text style={styles.locBlocked} testID="customer-location-blocked">
          Location is blocked for this site, so the staff will confirm your order before it goes to the kitchen. To skip this next time,
          allow location for this page in your browser settings (tap the lock icon next to the address).
        </Text>
      ) : null}
      {st?.needs_name && st.can_order ? (
        <TextInput testID="customer-name-input" value={name} onChangeText={(v) => setName(v.slice(0, 30))} placeholder="Your name (shown to your table)"
          placeholderTextColor={colors.muted} style={styles.nameInput} />
      ) : null}
      {lines.map(([id, l]) => {
        const it = byId.get(id)!;
        return (
          <View key={id} style={styles.cartLine} testID={`customer-cart-line-${id}`}>
            <View style={styles.cartTop}>
              <VegMark veg={it.is_veg} />
              <Text style={[styles.itemName, styles.flex]} numberOfLines={2}>{it.name}</Text>
              <Stepper qty={l.qty} onQty={(q) => update(id, { qty: Math.min(q, 20) })} testID={`customer-cart-${id}-stepper`} />
            </View>
            <View style={styles.cartTop}>
              <Icon name="note-edit-outline" size={18} color={colors.muted} />
              <TextInput testID={`customer-cart-${id}-note`} value={l.note} onChangeText={(note) => update(id, { note: note.slice(0, 140) })}
                placeholder="Add a note (e.g. less spicy)" placeholderTextColor={colors.muted} style={styles.noteInput} />
              <Text style={styles.lineTotal}>{formatPaise(lineTotals(it.price_paise, l.qty, it.tax_rate).total)}</Text>
            </View>
          </View>
        );
      })}
      <View style={styles.summary} testID="customer-cart-summary">
        <Row label="Items" value={formatPaise(totals.subtotal)} />
        <Row label="GST" value={formatPaise(totals.tax)} />
        <Row label="Total (incl. GST)" value={formatPaise(totals.total)} strong testID="customer-cart-total" />
        <Text style={styles.payNote} testID="customer-pay-note">{payNow
          ? "You pay the items and GST now with UPI. Your order goes to the kitchen once the payment is confirmed. Any service charge is settled on the final bill."
          : "Pay at the end of your meal. Prices are confirmed by the restaurant when you order."}</Text>
      </View>
    </Sheet>
  );
}

function Row({ label, value, strong, testID }: { label: string; value: string; strong?: boolean; testID?: string }) {
  const styles = useStyles();
  return (
    <View style={styles.sumRow}>
      <Text style={[styles.sumLabel, strong && styles.sumStrong]}>{label}</Text>
      <Text style={[styles.sumValue, strong && styles.sumStrong]} testID={testID}>{value}</Text>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  center: { flex: 1, alignItems: "center", justifyContent: "center", backgroundColor: c.surface },
  flex: { flex: 1 },
  ordersBtn: { minHeight: 44, flexDirection: "row", alignItems: "center", gap: spacing.xs, paddingHorizontal: spacing.sm },
  ordersBtnText: { fontSize: fontSize.base, fontWeight: "700", color: c.brandPrimary },
  filters: { backgroundColor: c.surfaceSecondary, paddingHorizontal: spacing.lg, paddingBottom: spacing.md, gap: spacing.md, borderBottomWidth: 1, borderBottomColor: c.border },
  search: { height: 44, flexDirection: "row", alignItems: "center", gap: spacing.sm, paddingHorizontal: spacing.md, borderRadius: radius.md, backgroundColor: c.surfaceTertiary },
  searchInput: { flex: 1, fontSize: fontSize.lg, color: c.onSurface, height: 44 },
  chips: { gap: spacing.sm, paddingRight: spacing.lg },
  chip: { height: 36, flexDirection: "row", alignItems: "center", gap: spacing.xs, paddingHorizontal: spacing.md, borderRadius: radius.pill, borderWidth: 1, borderColor: c.border, backgroundColor: c.surfaceSecondary },
  chipActive: { backgroundColor: c.brandPrimary, borderColor: c.brandPrimary },
  chipText: { fontSize: fontSize.base, fontWeight: "600", color: c.onSurfaceSecondary },
  chipTextActive: { color: c.onBrandPrimary },
  dot: { width: 10, height: 10, borderRadius: 5 },
  list: { padding: spacing.lg, gap: spacing.xl, paddingBottom: 120, maxWidth: 720, width: "100%", alignSelf: "center" },
  empty: { textAlign: "center", color: c.muted, fontSize: fontSize.lg, paddingVertical: spacing["2xl"] },
  group: { gap: spacing.md },
  groupTitle: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  card: { flexDirection: "row", gap: spacing.md, padding: spacing.lg, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border },
  soldOut: { opacity: 0.55 },
  gridWrap: { flexDirection: "row", flexWrap: "wrap", gap: spacing.md },
  gridCard: { flexDirection: "column-reverse", flexBasis: "47%", flexGrow: 1, justifyContent: "flex-end" },
  compactCard: { paddingVertical: spacing.sm },
  nameRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  itemName: { fontSize: fontSize.lg, fontWeight: "700", color: c.onSurface, flexShrink: 1 },
  desc: { fontSize: fontSize.base, color: c.muted, marginTop: spacing.xs, lineHeight: 19 },
  price: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface, marginTop: spacing.sm },
  incl: { fontSize: fontSize.sm, fontWeight: "500", color: c.muted },
  side: { alignItems: "center", justifyContent: "flex-end", gap: spacing.sm, minWidth: 104 },
  photo: { width: 96, height: 80, borderRadius: radius.sm },
  soldOutText: { fontSize: fontSize.base, fontWeight: "700", color: c.error },
  addBtn: { minWidth: 96, height: 40, borderRadius: radius.md, borderWidth: 1.5, borderColor: c.brandPrimary, alignItems: "center", justifyContent: "center", backgroundColor: c.surfaceSecondary },
  addText: { fontSize: fontSize.lg, fontWeight: "800", color: c.brandPrimary },
  stepper: { flexDirection: "row", alignItems: "center", height: 40, borderRadius: radius.md, backgroundColor: c.brandPrimary },
  stepBtn: { width: 36, height: 40, alignItems: "center", justifyContent: "center" },
  stepQty: { minWidth: 24, textAlign: "center", fontSize: fontSize.lg, fontWeight: "800", color: c.onBrandPrimary },
  bar: { paddingHorizontal: spacing.lg, paddingTop: spacing.md, backgroundColor: c.surfaceSecondary, borderTopWidth: 1, borderTopColor: c.border },
  barBtn: { minHeight: 56, borderRadius: radius.md, backgroundColor: c.brandPrimary, flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: spacing.lg, maxWidth: 720, width: "100%", alignSelf: "center" },
  barCount: { fontSize: fontSize.base, fontWeight: "700", color: c.onBrandPrimary },
  barText: { fontSize: fontSize.lg, fontWeight: "800", color: c.onBrandPrimary },
  cartLine: { gap: spacing.sm, paddingBottom: spacing.md, borderBottomWidth: 1, borderBottomColor: c.divider },
  cartTop: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  noteInput: { flex: 1, height: 40, fontSize: fontSize.base, color: c.onSurface, borderBottomWidth: 1, borderBottomColor: c.border },
  lineTotal: { fontSize: fontSize.base, fontWeight: "700", color: c.onSurface, minWidth: 80, textAlign: "right" },
  summary: { gap: spacing.sm },
  sumRow: { flexDirection: "row", justifyContent: "space-between" },
  sumLabel: { fontSize: fontSize.base, color: c.onSurfaceTertiary },
  sumValue: { fontSize: fontSize.base, color: c.onSurface, fontWeight: "600" },
  sumStrong: { fontSize: fontSize.lg, fontWeight: "800", color: c.onSurface },
  payNote: { fontSize: fontSize.sm, color: c.muted, marginTop: spacing.xs },
  footer: { gap: spacing.sm },
  locBlocked: { fontSize: fontSize.base, color: c.onWarning, backgroundColor: c.warning, padding: spacing.md, borderRadius: radius.md },
  nameInput: { height: 48, paddingHorizontal: spacing.md, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, color: c.onSurface, fontSize: fontSize.lg, backgroundColor: c.surfaceSecondary },
}));
