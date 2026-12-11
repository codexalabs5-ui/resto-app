// Success / error toasts (react-native-toast-message; <Toast /> is mounted once in app/_layout.tsx).
import Toast from "react-native-toast-message";

export function toastOk(text: string) {
  Toast.show({ type: "success", text1: text, visibilityTime: 2500 });
}

export function toastError(e: unknown) {
  Toast.show({ type: "error", text1: e instanceof Error ? e.message : String(e), visibilityTime: 4000 });
}
