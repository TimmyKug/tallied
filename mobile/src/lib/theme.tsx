// Material 3 design tokens and the theme context.
//
// Colours are a Material 3 scheme built from a seed colour: Tallied's teal, or on Android 12+
// the phone's wallpaper colour (dynamic colour, "Material You"), as the system builds its own.
// Text uses the platform's system font (Roboto on Android, SF on iOS) on the Material 3 type scale.

import { argbFromHex, Hct, hexFromArgb, MaterialDynamicColors, SchemeTonalSpot } from "@material/material-color-utilities";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useState } from "react";
import { AppState, Platform, type TextStyle, useColorScheme } from "react-native";
import { systemAccent } from "../../modules/system-colors";
import { setNumberLocale } from "./format";
import { getPref, setPref } from "./storage";

/** Tallied's own colour, the seed of its scheme. */
export const BRAND = "#0d9488";

const ROLES = [
  "primary",
  "onPrimary",
  "primaryContainer",
  "onPrimaryContainer",
  "secondary",
  "onSecondary",
  "secondaryContainer",
  "onSecondaryContainer",
  "tertiary",
  "onTertiary",
  "tertiaryContainer",
  "onTertiaryContainer",
  "error",
  "onError",
  "errorContainer",
  "onErrorContainer",
  "surface",
  "onSurface",
  "onSurfaceVariant",
  "surfaceContainerLowest",
  "surfaceContainerLow",
  "surfaceContainer",
  "surfaceContainerHigh",
  "surfaceContainerHighest",
  "surfaceBright",
  "outline",
  "outlineVariant",
  "inverseSurface",
  "inverseOnSurface",
  "inversePrimary",
] as const;

type Role = (typeof ROLES)[number];

export type Colors = Record<Role, string> & {
  /** Money in and positive changes; money out uses `neg`. */
  pos: string;
  posContainer: string;
  onPosContainer: string;
  neg: string;
  /** Transfers seen from one account: a direction, but no income or spending. */
  posDim: string;
  negDim: string;
  warn: string;
  warnContainer: string;
  onWarnContainer: string;

  // Names the screens use, mapped onto the roles above.
  /** Page background. */
  bg: string;
  /** Cards, list groups and sheets on the page background. */
  card: string;
  /** Filled controls and placeholders on a card or page (surfaceContainerHigh). */
  surface2: string;
  /** Tracks and stronger fills (surfaceContainerHighest). */
  surface3: string;
  /** Hairlines and dividers (outlineVariant). */
  border: string;
  text: string;
  muted: string;
  faint: string;
  accent: string;
  accentInk: string;
  accentSoft: string;
  onAccentSoft: string;
  shadow: string;
  overlay: string;
};

// Fixed colours for money: green and red read the same whatever the wallpaper.
const MONEY = {
  light: { pos: "#006d30", posContainer: "#95f8a7", onPosContainer: "#005323", neg: "#ba1a1a", posDim: "#246842", negDim: "#943635", warn: "#9b4500", warnContainer: "#ffdbca", onWarnContainer: "#763300" },
  dark: { pos: "#79db8d", posContainer: "#005323", onPosContainer: "#95f8a7", neg: "#ffb4ab", posDim: "#89c696", negDim: "#d9aea8", warn: "#ffb68e", warnContainer: "#763300", onWarnContainer: "#ffdbca" },
};

/** The Material 3 scheme (tonal spot, as Android's own) for a seed colour. */
export function makeColors(seed: string, isDark: boolean): Colors {
  const scheme = new SchemeTonalSpot(Hct.fromInt(argbFromHex(seed)), isDark, 0);
  const r = {} as Record<Role, string>;
  for (const role of ROLES) r[role] = hexFromArgb(MaterialDynamicColors[role].getArgb(scheme));
  const money = isDark ? MONEY.dark : MONEY.light;
  return {
    ...r,
    ...money,
    error: money.neg,
    bg: isDark ? r.surface : r.surfaceContainerLow,
    card: isDark ? r.surfaceContainer : r.surfaceContainerLowest,
    surface2: r.surfaceContainerHigh,
    surface3: r.surfaceContainerHighest,
    border: r.outlineVariant,
    text: r.onSurface,
    muted: r.onSurfaceVariant,
    faint: r.outline,
    accent: r.primary,
    accentInk: r.onPrimary,
    accentSoft: r.primaryContainer,
    onAccentSoft: r.onPrimaryContainer,
    shadow: "#000000",
    overlay: "rgba(0,0,0,0.32)",
  };
}

export const light = makeColors(BRAND, false);
export const dark = makeColors(BRAND, true);

/** Font weights of the system font (Roboto on Android, SF on iOS). */
export const fonts = {
  sans: { fontWeight: "400" },
  medium: { fontWeight: "500" },
  semibold: { fontWeight: "600" },
  bold: { fontWeight: "700" },
} satisfies Record<string, TextStyle>;

/** Material 3 type scale. */
export const type = {
  displayLarge: { fontSize: 57, lineHeight: 64, letterSpacing: -0.25, ...fonts.sans },
  displayMedium: { fontSize: 45, lineHeight: 52, ...fonts.sans },
  displaySmall: { fontSize: 36, lineHeight: 44, ...fonts.sans },
  headlineLarge: { fontSize: 32, lineHeight: 40, ...fonts.sans },
  headlineMedium: { fontSize: 28, lineHeight: 36, ...fonts.sans },
  headlineSmall: { fontSize: 24, lineHeight: 32, ...fonts.sans },
  titleLarge: { fontSize: 22, lineHeight: 28, ...fonts.sans },
  titleMedium: { fontSize: 16, lineHeight: 24, letterSpacing: 0.15, ...fonts.medium },
  titleSmall: { fontSize: 14, lineHeight: 20, letterSpacing: 0.1, ...fonts.medium },
  bodyLarge: { fontSize: 16, lineHeight: 24, letterSpacing: 0.5, ...fonts.sans },
  bodyMedium: { fontSize: 14, lineHeight: 20, letterSpacing: 0.25, ...fonts.sans },
  bodySmall: { fontSize: 12, lineHeight: 16, letterSpacing: 0.4, ...fonts.sans },
  labelLarge: { fontSize: 14, lineHeight: 20, letterSpacing: 0.1, ...fonts.medium },
  labelMedium: { fontSize: 12, lineHeight: 16, letterSpacing: 0.5, ...fonts.medium },
  labelSmall: { fontSize: 11, lineHeight: 16, letterSpacing: 0.5, ...fonts.medium },
} satisfies Record<string, TextStyle>;

/** Material 3 corner radii. */
export const shape = { xs: 4, sm: 8, md: 12, lg: 16, xl: 28, full: 999 };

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
/** "wallpaper": the phone's colours where Android offers them (12+); "tallied": Tallied's teal. */
export type ColourPref = "wallpaper" | "tallied";

type ThemeCtx = {
  c: Colors;
  dark: boolean;
  pref: ThemePref;
  setPref: (p: ThemePref) => void;
  colours: ColourPref;
  setColours: (p: ColourPref) => void;
  /** Whether this phone offers wallpaper colours. */
  canUseWallpaper: boolean;
  numbers: string;
  setNumbers: (n: string) => void;
};
const Ctx = createContext<ThemeCtx>({
  c: light,
  dark: false,
  pref: "system",
  setPref: () => {},
  colours: "wallpaper",
  setColours: () => {},
  canUseWallpaper: false,
  numbers: "",
  setNumbers: () => {},
});

export function ThemeProvider({ children }: { children: ReactNode }) {
  const system = useColorScheme();
  const [pref, setP] = useState<ThemePref>("system");
  const [colours, setC] = useState<ColourPref>("wallpaper");
  const [numbers, setN] = useState("");
  const [wallpaper, setWallpaper] = useState<string | null>(() => systemAccent());
  useEffect(() => {
    getPref("theme").then((v) => v && setP(v as ThemePref));
    getPref("colours").then((v) => v && setC(v as ColourPref));
    getPref("numbers").then((v) => {
      if (v) {
        setNumberLocale(v);
        setN(v);
      }
    });
  }, []);
  // A new wallpaper changes the system's colours while the app is in the background.
  useEffect(() => {
    if (Platform.OS !== "android") return;
    const sub = AppState.addEventListener("change", (s) => s === "active" && setWallpaper(systemAccent()));
    return () => sub.remove();
  }, []);
  const isDark = pref === "system" ? system === "dark" : pref === "dark";
  const seed = colours === "wallpaper" && wallpaper ? wallpaper : BRAND;
  const value = useMemo(
    () => ({
      c: seed === BRAND ? (isDark ? dark : light) : makeColors(seed, isDark),
      dark: isDark,
      pref,
      setPref: (p: ThemePref) => {
        setP(p);
        setPref("theme", p);
      },
      colours,
      setColours: (p: ColourPref) => {
        setC(p);
        setPref("colours", p);
      },
      canUseWallpaper: wallpaper != null,
      /** Number format: "" follows the phone, or a locale such as "de-DE". */
      numbers,
      setNumbers: (n: string) => {
        setNumberLocale(n || null);
        setN(n);
        setPref("numbers", n);
      },
    }),
    [isDark, seed, pref, colours, wallpaper, numbers],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useTheme = () => useContext(Ctx);
