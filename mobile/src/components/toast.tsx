// Small toasts at the bottom of the screen, with an optional action ("Undo").

import { createContext, type ReactNode, useCallback, useContext, useRef, useState } from "react";
import { Animated, Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { fonts, useTheme } from "@/lib/theme";

type Toast = { id: number; text: string; tone?: "neg"; action?: { label: string; run: () => void } };
type Show = (text: string, opts?: { tone?: "neg"; action?: Toast["action"] }) => void;

const Ctx = createContext<Show>(() => {});
export const useToast = () => useContext(Ctx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const { c, dark } = useTheme();
  const insets = useSafeAreaInsets();
  const [toast, setToast] = useState<Toast | null>(null);
  const [anim] = useState(() => new Animated.Value(0));
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const hide = useCallback(() => {
    Animated.timing(anim, { toValue: 0, duration: 180, useNativeDriver: true }).start(() => setToast(null));
  }, [anim]);

  const show: Show = useCallback(
    (text, opts) => {
      if (timer.current) clearTimeout(timer.current);
      setToast({ id: Date.now(), text, ...opts });
      Animated.spring(anim, { toValue: 1, useNativeDriver: true, speed: 18, bounciness: 6 }).start();
      timer.current = setTimeout(hide, opts?.action ? 6000 : 3200);
    },
    [anim, hide],
  );

  return (
    <Ctx.Provider value={show}>
      {children}
      {toast && (
        <Animated.View
          pointerEvents="box-none"
          style={{
            position: "absolute",
            left: 16,
            right: 16,
            bottom: insets.bottom + 84,
            opacity: anim,
            transform: [{ translateY: anim.interpolate({ inputRange: [0, 1], outputRange: [20, 0] }) }],
          }}
        >
          <View
            style={{
              flexDirection: "row",
              alignItems: "center",
              gap: 12,
              backgroundColor: dark ? c.surface3 : "#1f232b",
              borderRadius: 16,
              paddingHorizontal: 16,
              paddingVertical: 13,
              shadowColor: "#000",
              shadowOpacity: 0.25,
              shadowRadius: 16,
              shadowOffset: { width: 0, height: 8 },
              elevation: 8,
            }}
          >
            <Text style={{ flex: 1, color: toast.tone === "neg" ? "#fda4af" : "#f4f1ea", fontFamily: fonts.medium, fontSize: 14 }}>{toast.text}</Text>
            {toast.action && (
              <Pressable
                hitSlop={10}
                onPress={() => {
                  toast.action?.run();
                  hide();
                }}
              >
                <Text style={{ color: "#5eead4", fontFamily: fonts.semibold, fontSize: 14 }}>{toast.action.label}</Text>
              </Pressable>
            )}
          </View>
        </Animated.View>
      )}
    </Ctx.Provider>
  );
}
