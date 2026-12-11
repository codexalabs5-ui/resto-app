import { Redirect } from "expo-router";
import { ActivityIndicator, View } from "react-native";

import { useAuth } from "@/src/auth";
import { homeFor } from "@/src/navigation";
import { useTheme } from "@/src/theme";

export default function Index() {
  const { status, user } = useAuth();
  const { colors } = useTheme();
  if (status === "loading") {
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", backgroundColor: colors.surface }}>
        <ActivityIndicator testID="app-loading" color={colors.brandPrimary} />
      </View>
    );
  }
  if (status === "signedOut" || !user) return <Redirect href="/login" />;
  return <Redirect href={homeFor(user.role) as never} />;
}
