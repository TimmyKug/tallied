// Material 3 snackbars at the bottom of the screen, with an optional action ("Undo").

import { createContext, type ReactNode, useCallback, useContext, useRef, useState } from "react";
import { Animated, Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { alpha, type as typeScale, useTheme } from "@/lib/theme";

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
    Animated.timing(anim, { toValue: 0, duration: 150, useNativeDriver: true }).start(() => setToast(null));
  }, [anim]);

  const show: Show = useCallback(
    (text, opts) => {
      if (timer.current) clearTimeout(timer.current);
      setToast({ id: Date.now(), text, ...opts });
      Animated.timing(anim, { toValue: 1, duration: 250, useNativeDriver: true }).start();
      timer.current = setTimeout(hide, opts?.action ? 6000 : 4000);
    },
    [anim, hide],
  );

  return (
    <Ctx.Provider value={show}>
      {children}
      {toast && (
        <Animated.View
          pointerEvents="box-none"
          accessibilityLiveRegion="polite"
          style={{
            position: "absolute",
            left: 16,
            right: 16,
            // Above the navigation bar.
            bottom: insets.bottom + 92,
            opacity: anim,
            transform: [{ translateY: anim.interpolate({ inputRange: [0, 1], outputRange: [16, 0] }) }],
          }}
        >
          <View
            style={{
              flexDirection: "row",
              alignItems: "center",
              gap: 8,
              minHeight: 48,
              backgroundColor: c.inverseSurface,
              borderRadius: 4,
              paddingLeft: 16,
              paddingRight: toast.action ? 8 : 16,
              paddingVertical: 6,
              shadowColor: "#000",
              shadowOpacity: 0.2,
              shadowRadius: 6,
              shadowOffset: { width: 0, height: 3 },
              elevation: 3,
            }}
          >
            <Text style={[typeScale.bodyMedium, { flex: 1, paddingVertical: 8, color: toast.tone === "neg" ? (dark ? "#ba1a1a" : "#ffb4ab") : c.inverseOnSurface }]}>{toast.text}</Text>
            {toast.action && (
              <Pressable
                accessibilityRole="button"
                hitSlop={8}
                android_ripple={{ color: alpha(c.inversePrimary, 0.12) }}
                style={{ paddingHorizontal: 12, height: 40, justifyContent: "center", borderRadius: 20, overflow: "hidden" }}
                onPress={() => {
                  toast.action?.run();
                  hide();
                }}
              >
                <Text style={[typeScale.labelLarge, { color: c.inversePrimary }]}>{toast.action.label}</Text>
              </Pressable>
            )}
          </View>
        </Animated.View>
      )}
    </Ctx.Provider>
  );
}
