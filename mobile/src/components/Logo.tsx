import { View } from "react-native";
import Svg, { G, Path, Rect } from "react-native-svg";
import { useTheme } from "@/lib/theme";
import { T } from "./ui";

export function LogoMark({ size = 32 }: { size?: number }) {
  const { c } = useTheme();
  return (
    <Svg width={size} height={size} viewBox="0 0 64 64">
      <Rect width={64} height={64} rx={16} fill={c.text} />
      <G strokeWidth={5} strokeLinecap="round">
        <Path d="M18 18v28M27 18v28M36 18v28M45 18v28" stroke={c.accent} />
        <Path d="M13 40 51 24" stroke={c.bg} />
      </G>
    </Svg>
  );
}

export function Logo({ size = 28 }: { size?: number }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
      <LogoMark size={size} />
      <T v="heading" style={{ fontSize: size, lineHeight: size + 2 }}>
        Tallied
      </T>
    </View>
  );
}

/** Soft tally-mark backdrop for the sign-in screen. */
export function TallyBackdrop() {
  const { c } = useTheme();
  return (
    <View pointerEvents="none" style={{ position: "absolute", inset: 0, opacity: 0.07 }}>
      <Svg width="100%" height="100%" preserveAspectRatio="xMidYMid slice" viewBox="0 0 400 800">
        {Array.from({ length: 12 }).flatMap((_, row) =>
          Array.from({ length: 4 }).map((__, col) => {
            const x = col * 120 + (row % 2) * 60 - 20;
            const y = row * 72 + 10;
            return (
              <G key={`${row}-${col}`} strokeWidth={4} strokeLinecap="round">
                {[0, 14, 28, 42].map((dx) => (
                  <Path key={dx} d={`M${x + dx} ${y}v40`} stroke={c.text} />
                ))}
                <Path d={`M${x - 8} ${y + 30}L${x + 50} ${y + 8}`} stroke={c.accent} />
              </G>
            );
          }),
        )}
      </Svg>
    </View>
  );
}
