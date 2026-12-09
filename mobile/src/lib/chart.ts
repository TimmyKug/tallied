// Pure geometry for the SVG charts (tested with node --test).

export type Pt = { x: number; y: number };

/** Smooth path through points (monotone cubic, like d3.curveMonotoneX): never overshoots. */
export function monotonePath(pts: Pt[]): string {
  const n = pts.length;
  if (!n) return "";
  if (n === 1) return `M${pts[0].x},${pts[0].y}`;
  const dx: number[] = [];
  const slope: number[] = [];
  for (let i = 0; i < n - 1; i++) {
    dx.push(pts[i + 1].x - pts[i].x);
    slope.push(dx[i] ? (pts[i + 1].y - pts[i].y) / dx[i] : 0);
  }
  const m: number[] = [slope[0]];
  for (let i = 1; i < n - 1; i++) {
    m.push(slope[i - 1] * slope[i] <= 0 ? 0 : (3 * (dx[i - 1] + dx[i])) / ((2 * dx[i] + dx[i - 1]) / slope[i - 1] + (dx[i] + 2 * dx[i - 1]) / slope[i]));
  }
  m.push(slope[n - 2]);
  let d = `M${r(pts[0].x)},${r(pts[0].y)}`;
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3;
    d += `C${r(pts[i].x + h)},${r(pts[i].y + m[i] * h)},${r(pts[i + 1].x - h)},${r(pts[i + 1].y - m[i + 1] * h)},${r(pts[i + 1].x)},${r(pts[i + 1].y)}`;
  }
  return d;
}

const r = (v: number) => Math.round(v * 100) / 100;

/** Linear scale. */
export function scale(d0: number, d1: number, r0: number, r1: number) {
  const span = d1 - d0 || 1;
  return (v: number) => r0 + ((v - d0) / span) * (r1 - r0);
}

/** min/max with some headroom, never a zero-height domain. */
export function paddedExtent(values: number[], padRatio = 0.12): [number, number] {
  if (!values.length) return [0, 1];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const pad = (max - min) * padRatio || Math.abs(max) * 0.05 || 1;
  return [min - pad, max + pad];
}

/** "Nice" round ticks for an axis (about `count` of them). */
export function niceTicks(min: number, max: number, count = 4): number[] {
  if (max <= min) return [min];
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((s) => s * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(Math.round(v / step) * step);
  return out;
}

/** Ticks that cover [0, max] completely (the last tick is at or above max). */
export function coverTicks(max: number, count = 3): number[] {
  const t = niceTicks(0, max, count);
  const step = t.length > 1 ? t[1] - t[0] : max || 1;
  while (t[t.length - 1] < max) t.push(t[t.length - 1] + step);
  return t;
}

/** SVG arc path for a donut segment, angles in radians clockwise from 12 o'clock. */
export function arcPath(cx: number, cy: number, rOuter: number, rInner: number, a0: number, a1: number): string {
  const large = a1 - a0 > Math.PI ? 1 : 0;
  const p = (rad: number, a: number) => [cx + rad * Math.sin(a), cy - rad * Math.cos(a)].map(r).join(",");
  return `M${p(rOuter, a0)}A${rOuter},${rOuter} 0 ${large} 1 ${p(rOuter, a1)}L${p(rInner, a1)}A${rInner},${rInner} 0 ${large} 0 ${p(rInner, a0)}Z`;
}

/** Index of the point whose x is closest to `x`. */
export function nearestIndex(xs: number[], x: number): number {
  let best = 0;
  for (let i = 1; i < xs.length; i++) if (Math.abs(xs[i] - x) < Math.abs(xs[best] - x)) best = i;
  return best;
}
