// Small design-system primitives. Styling lives here so pages stay readable.

import {
  type LucideIcon,
  AppWindow,
  ArrowLeftRight,
  Banknote,
  Briefcase,
  Car,
  CarTaxiFront,
  Circle,
  Coffee,
  Coins,
  Dumbbell,
  Fuel,
  Gift,
  GraduationCap,
  HeartPulse,
  House,
  IdCard,
  KeyRound,
  Lamp,
  Landmark,
  Laptop,
  Loader2,
  Package,
  Palette,
  PiggyBank,
  Pill,
  Plane,
  Receipt,
  Repeat,
  ShieldCheck,
  Shirt,
  ShoppingBag,
  ShoppingBasket,
  Sofa,
  Stethoscope,
  Ticket,
  TrainFront,
  TrendingUp,
  Tv,
  Undo2,
  Utensils,
  Wallet,
  Wifi,
  X,
  Zap,
} from "lucide-react";
import {
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type TextareaHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  useEffect,
  useRef,
} from "react";
import { cx, money } from "@/lib/format";

// --- buttons -------------------------------------------------------------------------------

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({
  variant = "secondary",
  size = "md",
  loading,
  icon: Icon,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: "sm" | "md";
  loading?: boolean;
  icon?: LucideIcon;
}) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-xl font-medium whitespace-nowrap transition",
        "disabled:opacity-50 disabled:pointer-events-none active:scale-[0.98]",
        size === "sm" ? "h-8 px-3 text-[13px]" : "h-10 px-4 text-sm",
        variant === "primary" && "bg-accent text-accent-ink hover:brightness-110 shadow-sm",
        variant === "secondary" && "bg-surface-2 text-ink border border-line hover:bg-surface-3",
        variant === "ghost" && "text-muted hover:text-ink hover:bg-surface-2",
        variant === "danger" && "bg-neg/10 text-neg hover:bg-neg/20",
        className,
      )}
    >
      {loading ? <Loader2 className="size-4 animate-spin" /> : Icon ? <Icon className="size-4" /> : null}
      {children}
    </button>
  );
}

export function IconButton({
  icon: Icon,
  label,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; label: string }) {
  return (
    <button
      {...rest}
      aria-label={label}
      title={label}
      className={cx(
        "inline-flex size-9 items-center justify-center rounded-xl text-muted transition hover:bg-surface-2 hover:text-ink",
        className,
      )}
    >
      <Icon className="size-[18px]" />
    </button>
  );
}

// --- surfaces ------------------------------------------------------------------------------

export function Card({
  className,
  children,
  as: As = "section",
}: {
  className?: string;
  children: ReactNode;
  as?: "section" | "div" | "article";
}) {
  return (
    <As className={cx("rounded-2xl border border-line bg-surface shadow-card", className)}>
      {children}
    </As>
  );
}

export function CardHeader({
  title,
  subtitle,
  action,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-3 px-5 pt-5 pb-3">
      <div>
        <h2 className="text-[15px] font-semibold tracking-tight">{title}</h2>
        {subtitle && <p className="mt-0.5 text-[13px] text-muted">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="font-display text-4xl leading-none tracking-tight sm:text-[44px]">{title}</h1>
        {subtitle && <p className="mt-2 text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

// --- form controls -------------------------------------------------------------------------

const control =
  "h-10 w-full rounded-xl border border-line bg-surface-2 px-3 text-sm text-ink placeholder:text-faint transition focus:border-accent focus:outline-none focus:ring-4 focus:ring-[var(--ring)]";

export function Input({ className, ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...rest} className={cx(control, className)} />;
}

export function Textarea({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...rest} className={cx(control, "h-auto py-2 leading-relaxed", className)} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select {...rest} className={cx(control, "appearance-none pr-8", className)}>
      {children}
    </select>
  );
}

export function Field({
  label,
  hint,
  children,
  className,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <label className={cx("block", className)}>
      <span className="mb-1.5 block text-[13px] font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-faint">{hint}</span>}
    </label>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={cx(
        "relative h-6 w-10 shrink-0 rounded-full transition",
        checked ? "bg-accent" : "bg-surface-3",
      )}
    >
      <span
        className={cx(
          "absolute top-0.5 size-5 rounded-full bg-white shadow transition-all",
          checked ? "left-[18px]" : "left-0.5",
        )}
      />
    </button>
  );
}

// --- data display --------------------------------------------------------------------------

export function Money({
  value,
  currency = "EUR",
  signed,
  colored,
  className,
  compact,
}: {
  value: string | number | null | undefined;
  currency?: string;
  signed?: boolean;
  colored?: boolean;
  className?: string;
  compact?: boolean;
}) {
  const n = value == null ? 0 : Number(value);
  return (
    <span
      className={cx(
        "num",
        colored && n > 0 && "text-pos",
        colored && n < 0 && "text-ink",
        className,
      )}
    >
      {money(value, currency, { sign: signed, compact })}
    </span>
  );
}

export function Badge({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: "neutral" | "accent" | "pos" | "neg" | "warn";
  className?: string;
}) {
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium",
        tone === "neutral" && "bg-surface-2 text-muted border border-line",
        tone === "accent" && "bg-accent-soft text-accent",
        tone === "pos" && "bg-pos/12 text-pos",
        tone === "neg" && "bg-neg/12 text-neg",
        tone === "warn" && "bg-warn/15 text-warn",
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Progress({ value, color, className }: { value: number; color?: string | null; className?: string }) {
  const v = Math.max(0, Math.min(100, value));
  const over = value > 100;
  return (
    <div className={cx("h-2 overflow-hidden rounded-full bg-surface-3", className)}>
      <div
        className="h-full rounded-full transition-[width] duration-700 ease-out"
        style={{
          width: `${v}%`,
          background: over ? "var(--neg)" : value > 85 ? "var(--warn)" : (color ?? "var(--accent)"),
        }}
      />
    </div>
  );
}

const ICONS: Record<string, LucideIcon> = {
  banknote: Banknote,
  house: House,
  "shopping-basket": ShoppingBasket,
  utensils: Utensils,
  "train-front": TrainFront,
  car: Car,
  "shopping-bag": ShoppingBag,
  "heart-pulse": HeartPulse,
  repeat: Repeat,
  "shield-check": ShieldCheck,
  ticket: Ticket,
  "graduation-cap": GraduationCap,
  gift: Gift,
  landmark: Landmark,
  "piggy-bank": PiggyBank,
  wallet: Wallet,
  transfer: ArrowLeftRight,
  briefcase: Briefcase,
  "undo-2": Undo2,
  "trending-up": TrendingUp,
  coins: Coins,
  "key-round": KeyRound,
  zap: Zap,
  wifi: Wifi,
  sofa: Sofa,
  package: Package,
  coffee: Coffee,
  fuel: Fuel,
  "car-taxi-front": CarTaxiFront,
  shirt: Shirt,
  laptop: Laptop,
  lamp: Lamp,
  pill: Pill,
  stethoscope: Stethoscope,
  dumbbell: Dumbbell,
  tv: Tv,
  "app-window": AppWindow,
  "id-card": IdCard,
  plane: Plane,
  palette: Palette,
  receipt: Receipt,
};

export function CategoryDot({
  icon,
  color,
  size = "md",
}: {
  icon?: string | null;
  color?: string | null;
  size?: "sm" | "md" | "lg";
}) {
  const Icon = (icon && ICONS[icon]) || Circle;
  const c = color ?? "#8d94a2";
  return (
    <span
      className={cx(
        "inline-flex shrink-0 items-center justify-center rounded-xl",
        size === "sm" && "size-7",
        size === "md" && "size-9",
        size === "lg" && "size-11",
      )}
      style={{ background: `${c}22`, color: c }}
    >
      <Icon className={size === "sm" ? "size-3.5" : "size-[18px]"} strokeWidth={2} />
    </span>
  );
}

export function Initials({ name, color }: { name: string; color?: string | null }) {
  const letters = name
    .replace(/[^\p{L}\p{N} ]/gu, "")
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
  return (
    <span
      className="inline-flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-3 text-xs font-semibold text-muted"
      style={color ? { background: `${color}22`, color } : undefined}
    >
      {letters || "?"}
    </span>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cx("size-5 animate-spin text-muted", className)} />;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-lg bg-surface-2", className)} />;
}

export function Empty({
  icon: Icon,
  title,
  children,
  action,
}: {
  icon: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center px-6 py-14 text-center">
      <span className="mb-4 inline-flex size-12 items-center justify-center rounded-2xl bg-accent-soft text-accent">
        <Icon className="size-6" />
      </span>
      <h3 className="font-semibold">{title}</h3>
      {children && <p className="mt-1 max-w-sm text-sm text-muted">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p className="rounded-xl bg-neg/10 px-3 py-2 text-sm text-neg">
      {error instanceof Error ? error.message : String(error)}
    </p>
  );
}

// --- overlays ------------------------------------------------------------------------------

/** Modal dialog on the native <dialog> element (focus trap and Esc for free). */
export function Dialog({
  open,
  onClose,
  title,
  children,
  wide,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      className={cx(
        "m-auto w-[calc(100%-2rem)] rounded-3xl border border-line bg-surface p-0 text-ink shadow-2xl backdrop:bg-black/50 backdrop:backdrop-blur-sm",
        wide ? "max-w-2xl" : "max-w-md",
      )}
    >
      {open && (
        <div className="animate-in">
          <div className="flex items-center justify-between px-6 pt-5 pb-2">
            <h2 className="font-display text-2xl">{title}</h2>
            <IconButton icon={X} label="Close" onClick={onClose} />
          </div>
          <div className="px-6 pb-6">{children}</div>
        </div>
      )}
    </dialog>
  );
}

/** Side panel sliding in from the right (bottom sheet on phones). */
export function Sheet({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  return (
    <div className={cx("fixed inset-0 z-50", !open && "pointer-events-none")} aria-hidden={!open}>
      <div
        className={cx("absolute inset-0 bg-black/40 backdrop-blur-[2px] transition-opacity", open ? "opacity-100" : "opacity-0")}
        onClick={onClose}
      />
      <aside
        role="dialog"
        aria-modal="true"
        className={cx(
          "absolute flex flex-col border-line bg-surface shadow-2xl transition-transform duration-300 ease-out",
          "inset-x-0 bottom-0 max-h-[88dvh] rounded-t-3xl border-t sm:inset-y-0 sm:right-0 sm:left-auto sm:max-h-none sm:w-[440px] sm:rounded-none sm:rounded-l-3xl sm:border-t-0 sm:border-l",
          open ? "visible translate-x-0 translate-y-0" : "invisible translate-y-full sm:translate-x-full sm:translate-y-0",
        )}
        // Hide after the slide-out finishes so a closed sheet never peeks in or takes focus.
        style={{ transition: `transform 300ms ease-out, visibility 0s ${open ? "0s" : "300ms"}` }}
      >
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0 flex-1">{title}</div>
          <IconButton icon={X} label="Close" onClick={onClose} />
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-5">{open && children}</div>
      </aside>
    </div>
  );
}
