import MaterialDesignIcons from "@react-native-vector-icons/material-design-icons";

type Props = { name: string; size?: number; color: string };

export function Icon({ name, size = 22, color }: Props) {
  // Names come from our own NAV_ITEMS/constants; cast keeps call sites simple.
  return <MaterialDesignIcons name={name as never} size={size} color={color} />;
}
