import { Tabs } from "expo-router";
import { NativeTabs } from "expo-router/unstable-native-tabs";
import * as Haptics from "expo-haptics";
import { Platform, useWindowDimensions } from "react-native";

import { useAuth } from "@/src/auth";
import { Icon } from "@/src/components/icon";
import { canSee, usesNativeTabs, WIDE_BREAKPOINT } from "@/src/navigation";
import { useTheme } from "@/src/theme";

export default function TabsLayout() {
  const { user } = useAuth();
  const { colors } = useTheme();
  const { width } = useWindowDimensions();
  const wide = width >= WIDE_BREAKPOINT;
  const role = user?.role;

  if (usesNativeTabs && !wide) {
    return (
      <NativeTabs tintColor={colors.brandPrimary}>
        <NativeTabs.Trigger name="orders" hidden={!canSee(role, "orders")}>
          <NativeTabs.Trigger.Icon sf="list.bullet.rectangle" />
          <NativeTabs.Trigger.Label>Orders</NativeTabs.Trigger.Label>
        </NativeTabs.Trigger>
        <NativeTabs.Trigger name="menu" hidden={!canSee(role, "menu")}>
          <NativeTabs.Trigger.Icon sf="fork.knife" />
          <NativeTabs.Trigger.Label>Menu</NativeTabs.Trigger.Label>
        </NativeTabs.Trigger>
        <NativeTabs.Trigger name="tables" hidden={!canSee(role, "tables")}>
          <NativeTabs.Trigger.Icon sf="square.grid.2x2" />
          <NativeTabs.Trigger.Label>Tables</NativeTabs.Trigger.Label>
        </NativeTabs.Trigger>
        <NativeTabs.Trigger name="more">
          <NativeTabs.Trigger.Icon sf="ellipsis.circle" />
          <NativeTabs.Trigger.Label>More</NativeTabs.Trigger.Label>
        </NativeTabs.Trigger>
      </NativeTabs>
    );
  }

  const tab = (name: "orders" | "menu" | "tables" | "more", title: string, icon: string, visible: boolean) => (
    <Tabs.Screen
      name={name}
      options={{
        title,
        href: visible ? undefined : null,
        tabBarButtonTestID: `tab-${name}`,
        tabBarIcon: ({ color }) => <Icon name={icon} size={24} color={String(color)} />,
      }}
    />
  );

  return (
    <Tabs
      // On tablet/web the sidebar is the navigation; hide the bottom bar.
      tabBar={wide ? () => null : undefined}
      screenListeners={{
        tabPress: () => {
          if (Platform.OS !== "web") void Haptics.selectionAsync();
        },
      }}
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: colors.brandPrimary,
        tabBarInactiveTintColor: colors.muted,
        tabBarStyle: {
          backgroundColor: colors.surfaceSecondary,
          borderTopColor: colors.border,
          ...(Platform.OS === "web" ? { height: 64 } : {}),
        },
        tabBarItemStyle: { alignSelf: "center" },
        tabBarLabelStyle: { fontSize: 12, fontWeight: "600" },
      }}
    >
      {tab("orders", "Orders", "receipt-text-outline", canSee(role, "orders"))}
      {tab("menu", "Menu", "silverware-fork-knife", canSee(role, "menu"))}
      {tab("tables", "Tables", "table-furniture", canSee(role, "tables"))}
      {tab("more", "More", "dots-horizontal-circle-outline", !wide)}
    </Tabs>
  );
}
