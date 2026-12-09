// Design tokens, mirrored from the web app (frontend/src/index.css), and the theme context.

import { createContext, type ReactNode, useContext, useEffect, useMemo, useState } from "react";
import { useColorScheme } from "react-native";
import { setNumberLocale } from "./format";
import { getPref, setPref } from "./storage";

export const light = {
  bg: "#f6f3ec",
  surface: "#ffffff",
  surface2: "#f1ede4",
  surface3: "#e9e4d9",
  border: "#e3ddd0",
  text: "#191c22",
  muted: "#6b6f78",
  faint: "#a29f97",
  accent: "#0d9488",
  accentInk: "#ffffff",
  accentSoft: "#ccfbf1",
  pos: "#15803d",
  neg: "#be123c",
  warn: "#b45309",
  shadow: "#1a140a",
  overlay: "rgba(20,16,8,0.45)",
};

export type Colors = typeof light;

export const dark: Colors = {
  bg: "#0b0e13",
  surface: "#12161d",
  surface2: "#181d26",
  surface3: "#212835",
  border: "#232a36",
  text: "#ece9e2",
  muted: "#8d94a2",
  faint: "#5b6271",
  accent: "#5eead4",
  accentInk: "#062b27",
  accentSoft: "rgba(94,234,212,0.12)",
  pos: "#4ade80",
  neg: "#fb7185",
  warn: "#fbbf24",
  shadow: "#000000",
  overlay: "rgba(0,0,0,0.6)",
};

export const fonts = {
  sans: "Inter_400Regular",
  medium: "Inter_500Medium",
  semibold: "Inter_600SemiBold",
  bold: "Inter_700Bold",
  display: "InstrumentSerif_400Regular",
};

/** Colours for charts and pickers (same palette as the web's colour choices). */
export const PALETTE = ["#0d9488", "#6366f1", "#f59e0b", "#ec4899", "#22c55e", "#3b82f6", "#ef4444", "#a855f7", "#14b8a6", "#f97316"];

/** `#rrggbb` + alpha (0–1) → `#rrggbbaa`. Other colour strings come back unchanged. */
export function alpha(color: string, a: number) {
  if (/^#[0-9a-f]{6}$/i.test(color)) {
    return color + Math.round(a * 255).toString(16).padStart(2, "0");
  }
  return color;
}

export type ThemePref = "system" | "light" | "dark";

type ThemeCtx = { c: Colors; dark: boolean; pref: ThemePref; setPref: (p: ThemePref) => void; numbers: string; setNumbers: (n: string) => void };
const Ctx = createContext<ThemeCtx>({ c: light, dark: false, pref: "system", setPref: () => {}, numbers: "", setNumbers: () => {} });

export function ThemeProvider({ children }: { children: ReactNode }) {
  const system = useColorScheme();
  const [pref, setP] = useState<ThemePref>("system");
  const [numbers, setN] = useState("");
  useEffect(() => {
    getPref("theme").then((v) => v && setP(v as ThemePref));
    getPref("numbers").then((v) => {
      if (v) {
        setNumberLocale(v);
        setN(v);
      }
    });
  }, []);
  const isDark = pref === "system" ? system === "dark" : pref === "dark";
  const value = useMemo(
    () => ({
      c: isDark ? dark : light,
      dark: isDark,
      pref,
      setPref: (p: ThemePref) => {
        setP(p);
        setPref("theme", p);
      },
      /** Number format: "" follows the phone, or a locale such as "de-DE". */
      numbers,
      setNumbers: (n: string) => {
        setNumberLocale(n || null);
        setN(n);
        setPref("numbers", n);
      },
    }),
    [isDark, pref, numbers],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useTheme = () => useContext(Ctx);
