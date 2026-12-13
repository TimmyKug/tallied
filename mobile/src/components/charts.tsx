// SVG charts themed with the design tokens. Touch and drag to read values.

import { type ReactNode, useMemo, useState } from "react";
import { type LayoutChangeEvent, type GestureResponderEvent, Platform, Text, View } from "react-native";
import Svg, { Circle, Defs, G, Line, LinearGradient, Path, Rect, Stop, Text as SvgText, TSpan } from "react-native-svg";
import { arcPath, coverTicks, monotonePath, nearestIndex, niceTicks, paddedExtent, scale } from "@/lib/chart";
import { date, money, monthLabel, toNum } from "@/lib/format";
import { fonts, useTheme } from "@/lib/theme";
import type { CashFlowPoint, CategorySlice } from "@/lib/types";
import { T } from "./ui";

// The web build (screenshots) would draw SVG text in a serif font; phones use the system font.
const SVG_FONT = Platform.OS === "web" ? "system-ui, sans-serif" : undefined;

function useWidth(initial = 0) {
  const [w, setW] = useState(initial);
  const onLayout = (e: LayoutChangeEvent) => setW(Math.round(e.nativeEvent.layout.width));
  return [w, onLayout] as const;
}

/** Touch handlers that report the x position while the finger is down (null when lifted). */
function useScrub() {
  const [x, setX] = useState<number | null>(null);
  const handlers = {
    onStartShouldSetResponder: () => true,
    onMoveShouldSetResponder: () => true,
    // Let the page scroll vertically; we only want horizontal drags once it started.
    onResponderTerminationRequest: () => true,
    onResponderGrant: (e: GestureResponderEvent) => setX(e.nativeEvent.locationX),
    onResponderMove: (e: GestureResponderEvent) => setX(e.nativeEvent.locationX),
    onResponderRelease: () => setX(null),
    onResponderTerminate: () => setX(null),
  };
  return [x, handlers] as const;
}

function Tip({ x, width, children }: { x: number; width: number; children: ReactNode }) {
  const { c } = useTheme();
  const w = 150;
  const left = Math.max(0, Math.min(width - w, x - w / 2));
  return (
    <View
      pointerEvents="none"
      style={{
        position: "absolute",
        top: 0,
        left,
        width: w,
        backgroundColor: c.card,
        borderRadius: 12,
        borderWidth: 1,
        borderColor: c.border,
        paddingHorizontal: 10,
        paddingVertical: 7,
        shadowColor: "#000",
        shadowOpacity: 0.12,
        shadowRadius: 10,
        elevation: 4,
      }}
    >
      {children}
    </View>
  );
}

function TipLine({ color, label, value }: { color: string; label: string; value: string }) {
  const { c } = useTheme();
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
      <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: color }} />
      <Text style={{ color: c.muted, ...fonts.sans, fontSize: 11, flex: 1 }}>{label}</Text>
      <Text style={{ color: c.text, ...fonts.semibold, fontSize: 11, fontVariant: ["tabular-nums"] }}>{value}</Text>
    </View>
  );
}

/** Area chart for a balance over time, with an optional uncertainty band. */
export function BalanceArea({
  data,
  height = 200,
  band,
  color,
  showAxis = true,
  id = "bal",
  currency = "EUR",
  label = "Balance",
}: {
  data: { date: string; value: number; low?: number; high?: number }[];
  height?: number;
  band?: boolean;
  color?: string;
  showAxis?: boolean;
  id?: string;
  currency?: string;
  label?: string;
}) {
  const { c } = useTheme();
  const col = color ?? c.accent;
  const [width, onLayout] = useWidth();
  const [touchX, handlers] = useScrub();
  const axisW = showAxis ? 46 : 0;
  const top = showAxis ? 8 : 4;
  const bottom = showAxis ? 20 : 4;
  const geo = useMemo(() => {
    if (!width || data.length < 2) return null;
    const vals = data.flatMap((d) => [d.value, d.low ?? d.value, d.high ?? d.value]);
    const [min, max] = paddedExtent(vals);
    const x = scale(0, data.length - 1, axisW, width - 2);
    const y = scale(min, max, height - bottom, top);
    const pts = data.map((d, i) => ({ x: x(i), y: y(d.value) }));
    const line = monotonePath(pts);
    const area = `${line}L${pts[pts.length - 1].x},${height - bottom}L${pts[0].x},${height - bottom}Z`;
    let bandPath = "";
    if (band) {
      const hi = data.map((d, i) => ({ x: x(i), y: y(d.high ?? d.value) }));
      const lo = data.map((d, i) => ({ x: x(i), y: y(d.low ?? d.value) })).reverse();
      bandPath = `${monotonePath(hi)}L${lo[0].x},${lo[0].y}${monotonePath(lo).replace(/^M[^C]*/, "")}Z`;
    }
    const ticks = showAxis ? niceTicks(min, max, 3) : [];
    return { pts, line, area, bandPath, y, ticks, xs: pts.map((p) => p.x) };
  }, [width, data, height, band, showAxis, axisW, top, bottom]);

  const idx = geo && touchX !== null ? nearestIndex(geo.xs, touchX) : null;
  const xLabels = showAxis && geo ? [0, Math.floor((data.length - 1) / 2), data.length - 1] : [];

  return (
    <View style={{ height }} onLayout={onLayout} {...handlers}>
      {geo && (
        <Svg width={width} height={height}>
          <Defs>
            <LinearGradient id={`g-${id}`} x1="0" y1="0" x2="0" y2="1">
              <Stop offset="0" stopColor={col} stopOpacity={0.3} />
              <Stop offset="1" stopColor={col} stopOpacity={0} />
            </LinearGradient>
          </Defs>
          {geo.ticks.map((t) => (
            <G key={t}>
              <Line x1={axisW} x2={width} y1={geo.y(t)} y2={geo.y(t)} stroke={c.border} strokeDasharray="3 6" />
              <SvgText fontFamily={SVG_FONT} x={axisW - 6} y={geo.y(t) + 4} fontSize={10} fill={c.faint} textAnchor="end">
                {money(t, currency, { compact: true })}
              </SvgText>
            </G>
          ))}
          {xLabels.map((i, k) => (
            <SvgText fontFamily={SVG_FONT} key={i} x={geo.pts[i].x} y={height - 4} fontSize={10} fill={c.faint} textAnchor={k === 0 ? "start" : k === 2 ? "end" : "middle"}>
              {date(data[i].date)}
            </SvgText>
          ))}
          {band && <Path d={geo.bandPath} fill={col} fillOpacity={0.1} />}
          <Path d={geo.area} fill={`url(#g-${id})`} />
          <Path d={geo.line} stroke={col} strokeWidth={2.25} fill="none" strokeLinejoin="round" strokeLinecap="round" />
          {idx !== null && (
            <G>
              <Line x1={geo.pts[idx].x} x2={geo.pts[idx].x} y1={top} y2={height - bottom} stroke={c.faint} strokeDasharray="3 3" />
              <Circle cx={geo.pts[idx].x} cy={geo.pts[idx].y} r={4.5} fill={col} stroke={c.card} strokeWidth={2} />
            </G>
          )}
        </Svg>
      )}
      {geo && idx !== null && (
        <Tip x={geo.pts[idx].x} width={width}>
          <T v="caption" tone="muted" style={{ marginBottom: 2 }}>
            {date(data[idx].date, "long")}
          </T>
          <TipLine color={col} label={label} value={money(data[idx].value, currency)} />
        </Tip>
      )}
    </View>
  );
}

/** Income vs spending per month. Tap a month to see the numbers. */
export function CashFlowBars({ data, height = 220 }: { data: CashFlowPoint[]; height?: number }) {
  const { c } = useTheme();
  const [width, onLayout] = useWidth();
  const [touchX, handlers] = useScrub();
  const axisW = 44;
  const bottom = 20;
  const geo = useMemo(() => {
    if (!width || !data.length) return null;
    const max = Math.max(1, ...data.flatMap((d) => [toNum(d.income), toNum(d.expense)]));
    const ticks = coverTicks(max, 3);
    const top = ticks[ticks.length - 1];
    const y = scale(0, top, height - bottom, 8);
    const slot = (width - axisW) / data.length;
    const bw = Math.min(12, slot * 0.32);
    const centers = data.map((_, i) => axisW + slot * i + slot / 2);
    return { y, slot, bw, centers, ticks };
  }, [width, data, height]);
  const idx = geo && touchX !== null ? nearestIndex(geo.centers, touchX) : null;
  const bar = (x: number, v: number, fill: string, key: string) => {
    if (!geo) return null;
    const y0 = geo.y(0);
    const y1 = geo.y(v);
    const h = Math.max(0, y0 - y1);
    return <Rect key={key} x={x} y={y1} width={geo.bw} height={h} rx={Math.min(4, geo.bw / 2)} fill={fill} />;
  };
  return (
    <View style={{ height }} onLayout={onLayout} {...handlers}>
      {geo && (
        <Svg width={width} height={height}>
          {geo.ticks.map((t) => (
            <G key={t}>
              <Line x1={axisW} x2={width} y1={geo.y(t)} y2={geo.y(t)} stroke={c.border} strokeDasharray="3 6" />
              <SvgText fontFamily={SVG_FONT} x={axisW - 6} y={geo.y(t) + 4} fontSize={10} fill={c.faint} textAnchor="end">
                {money(t, "EUR", { compact: true })}
              </SvgText>
            </G>
          ))}
          {idx !== null && <Rect x={geo.centers[idx] - geo.slot / 2} y={4} width={geo.slot} height={height - bottom - 4} rx={8} fill={c.surface2} />}
          {data.map((d, i) => (
            <G key={d.period}>
              {bar(geo.centers[i] - geo.bw - 1.5, toNum(d.income), c.accent, "i")}
              {bar(geo.centers[i] + 1.5, toNum(d.expense), c.faint, "e")}
              {(data.length <= 6 || i % 2 === data.length % 2) && (
                <SvgText fontFamily={SVG_FONT} x={geo.centers[i]} y={height - 4} fontSize={10} fill={idx === i ? c.text : c.faint} textAnchor="middle">
                  {monthLabel(d.period)}
                </SvgText>
              )}
            </G>
          ))}
        </Svg>
      )}
      {geo && idx !== null && (
        <Tip x={geo.centers[idx]} width={width}>
          <T v="caption" tone="muted" style={{ marginBottom: 2 }}>
            {monthLabel(data[idx].period, true)}
          </T>
          <TipLine color={c.accent} label="Income" value={money(data[idx].income)} />
          <TipLine color={c.faint} label="Spending" value={money(data[idx].expense)} />
          <TipLine color="transparent" label="Net" value={money(data[idx].net, "EUR", { sign: true })} />
        </Tip>
      )}
    </View>
  );
}

/** Donut of category totals; tap a slice (or pass `selected`) to highlight it. */
export function CategoryDonut({ data, size = 180, center, selected, onSelect }: { data: CategorySlice[]; size?: number; center?: ReactNode; selected?: number | null; onSelect?: (i: number | null) => void }) {
  const { c } = useTheme();
  const rows = data.map((d) => ({ name: d.name, value: Math.max(0, toNum(d.total)), color: d.color ?? "#8d94a2" }));
  const total = rows.reduce((a, r) => a + r.value, 0) || 1;
  const gap = rows.length > 1 ? 0.035 : 0;
  const starts = rows.map((_, i) => rows.slice(0, i).reduce((acc, r) => acc + (r.value / total) * Math.PI * 2, 0));
  const segs = rows.map((r, i) => {
    const span = (r.value / total) * Math.PI * 2;
    return { ...r, a0: starts[i] + gap / 2, a1: starts[i] + Math.max(span - gap / 2, gap / 2 + 0.001) };
  });
  const R = size / 2;
  return (
    <View style={{ width: size, height: size }}>
      <Svg width={size} height={size}>
        {!rows.length && <Circle cx={R} cy={R} r={R * 0.86} stroke={c.surface3} strokeWidth={R * 0.28} fill="none" />}
        {segs.map((s, i) => (
          <Path
            key={`${s.name}-${i}`}
            d={arcPath(R, R, selected === i ? R : R - 3, R * 0.72, s.a0, s.a1)}
            fill={s.color}
            opacity={selected == null || selected === i ? 1 : 0.35}
            onPress={onSelect ? () => onSelect(selected === i ? null : i) : undefined}
          />
        ))}
      </Svg>
      {center && (
        <View pointerEvents="none" style={{ position: "absolute", inset: 0, alignItems: "center", justifyContent: "center" }}>
          {center}
        </View>
      )}
    </View>
  );
}

/** Mini sparkline (no axes, no touch). */
export function Sparkline({ values, width = 80, height = 28, color }: { values: number[]; width?: number; height?: number; color?: string }) {
  const { c } = useTheme();
  if (values.length < 2) return <View style={{ width, height }} />;
  const [min, max] = paddedExtent(values, 0.1);
  const x = scale(0, values.length - 1, 1, width - 1);
  const y = scale(min, max, height - 1, 1);
  return (
    <Svg width={width} height={height}>
      <Path d={monotonePath(values.map((v, i) => ({ x: x(i), y: y(v) })))} stroke={color ?? c.accent} strokeWidth={1.75} fill="none" />
    </Svg>
  );
}

export function Delta({ now, before, invert }: { now: number; before: number; invert?: boolean }) {
  if (!before) return null;
  const pct = ((now - before) / Math.abs(before)) * 100;
  const good = invert ? pct <= 0 : pct >= 0;
  return (
    <T v="caption" weight="medium" tone={good ? "pos" : "neg"} num>
      {pct >= 0 ? "▲" : "▼"} {Math.abs(pct).toFixed(0)}%
    </T>
  );
}

/** Horizontal bar list (payees, categories): label, bar and amount. */
export function BarList({ rows, currency = "EUR", onPress }: { rows: { key: string | number; label: string; value: number; color?: string | null; sub?: string; leading?: ReactNode }[]; currency?: string; onPress?: (key: string | number) => void }) {
  const { c } = useTheme();
  const max = Math.max(1, ...rows.map((r) => Math.abs(r.value)));
  return (
    <View style={{ gap: 12 }}>
      {rows.map((r) => (
        <View key={r.key} style={{ flexDirection: "row", alignItems: "center", gap: 10 }} onTouchEnd={onPress ? () => onPress(r.key) : undefined}>
          {r.leading}
          <View style={{ flex: 1, gap: 5 }}>
            <View style={{ flexDirection: "row", alignItems: "baseline", gap: 8 }}>
              <T v="small" weight="medium" numberOfLines={1} style={{ flex: 1 }}>
                {r.label}
              </T>
              <T v="small" num tone="muted">
                {money(r.value, currency)}
              </T>
            </View>
            <View style={{ height: 6, borderRadius: 3, backgroundColor: c.surface2, overflow: "hidden" }}>
              <View style={{ height: 6, borderRadius: 3, width: `${(Math.abs(r.value) / max) * 100}%`, backgroundColor: r.color ?? c.accent }} />
            </View>
            {r.sub && (
              <T v="caption" tone="faint">
                {r.sub}
              </T>
            )}
          </View>
        </View>
      ))}
    </View>
  );
}

export type FlowData = { nodes: { name: string; color: string; kind: string }[]; links: { source: number; target: number; value: string }[] };

/** Money flow: income sources → budget pool → categories (a three-column Sankey). */
export function MoneyFlow({ data }: { data: FlowData }) {
  const { c } = useTheme();
  const [width, onLayout] = useWidth();
  const pool = data.nodes.findIndex((n) => n.kind === "pool");
  const ins = data.links.filter((l) => l.target === pool && toNum(l.value) > 0);
  const outs = data.links.filter((l) => l.source === pool && toNum(l.value) > 0);
  const rows = Math.max(ins.length, outs.length, 3);
  const height = Math.max(220, rows * 34);
  const geo = useMemo(() => {
    if (!width || pool < 0) return null;
    const nw = 10;
    const pad = 8;
    const x0 = 0;
    const x1 = Math.round(width * 0.4);
    const x2 = Math.round(width * 0.6);
    const sumIn = ins.reduce((a, l) => a + toNum(l.value), 0);
    const sumOut = outs.reduce((a, l) => a + toNum(l.value), 0);
    const total = Math.max(sumIn, sumOut, 1);
    const k = Math.min((height - pad * Math.max(ins.length - 1, 0)) / total, (height - pad * Math.max(outs.length - 1, 0)) / total);
    const stack = (ls: typeof ins) => {
      const used = ls.reduce((a, l) => a + toNum(l.value) * k, 0) + pad * Math.max(ls.length - 1, 0);
      let y = (height - used) / 2;
      return ls.map((l) => {
        const h = Math.max(1.5, toNum(l.value) * k);
        const r = { y, h };
        y += h + pad;
        return r;
      });
    };
    const left = stack(ins);
    const right = stack(outs);
    const poolH = total * k;
    const poolY = (height - poolH) / 2;
    const ribbon = (xa: number, ya: number, xb: number, yb: number, h: number) => {
      const mx = (xa + xb) / 2;
      return `M${xa},${ya}C${mx},${ya} ${mx},${yb} ${xb},${yb}L${xb},${yb + h}C${mx},${yb + h} ${mx},${ya + h} ${xa},${ya + h}Z`;
    };
    let inOff = poolY + (poolH - sumIn * k) / 2;
    const inRibbons = ins.map((l, i) => {
      const h = left[i].h;
      const d = ribbon(x0 + nw, left[i].y, x1, inOff, h);
      inOff += h;
      return d;
    });
    let outOff = poolY + (poolH - sumOut * k) / 2;
    const outRibbons = outs.map((l, i) => {
      const h = right[i].h;
      const d = ribbon(x1 + nw, outOff, x2, right[i].y, h);
      outOff += h;
      return d;
    });
    return { nw, x0, x1, x2, left, right, poolY, poolH, inRibbons, outRibbons };
  }, [width, pool, ins, outs, height]);

  const node = (i: number) => data.nodes[i];
  return (
    <View style={{ height }} onLayout={onLayout}>
      {geo && (
        <Svg width={width} height={height}>
          {ins.map((l, i) => (
            <Path key={`ri${i}`} d={geo.inRibbons[i]} fill={node(l.source).color ?? c.faint} opacity={0.25} />
          ))}
          {outs.map((l, i) => (
            <Path key={`ro${i}`} d={geo.outRibbons[i]} fill={node(l.target).color ?? c.faint} opacity={0.25} />
          ))}
          {ins.map((l, i) => (
            <G key={`ni${i}`}>
              <Rect x={geo.x0} y={geo.left[i].y} width={geo.nw} height={geo.left[i].h} rx={3} fill={node(l.source).color ?? c.accent} />
              {geo.left[i].h > 9 && (
                <SvgText fontFamily={SVG_FONT} x={geo.x0 + geo.nw + 6} y={geo.left[i].y + geo.left[i].h / 2 + 4} fontSize={11} fill={c.text} fontWeight="500">
                  {node(l.source).name.slice(0, 16)}
                  <TSpan fontFamily={SVG_FONT} fill={c.muted}>
                    {` ${money(l.value, "EUR", { compact: true })}`}
                  </TSpan>
                </SvgText>
              )}
            </G>
          ))}
          <Rect x={geo.x1} y={geo.poolY} width={geo.nw} height={geo.poolH} rx={3} fill={node(pool).color ?? c.accent} />
          {outs.map((l, i) => (
            <G key={`no${i}`}>
              <Rect x={geo.x2} y={geo.right[i].y} width={geo.nw} height={geo.right[i].h} rx={3} fill={node(l.target).color ?? c.faint} />
              <SvgText fontFamily={SVG_FONT} x={geo.x2 + geo.nw + 6} y={geo.right[i].y + geo.right[i].h / 2 + 4} fontSize={11} fill={c.text} fontWeight="500">
                {node(l.target).name.slice(0, 14)}
                <TSpan fontFamily={SVG_FONT} fill={c.muted}>
                  {` ${money(l.value, "EUR", { compact: true })}`}
                </TSpan>
              </SvgText>
            </G>
          ))}
        </Svg>
      )}
    </View>
  );
}
