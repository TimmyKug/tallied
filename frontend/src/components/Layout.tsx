import {
  ArrowDownUp,
  Bell,
  ChartNoAxesCombined,
  LayoutDashboard,
  LogOut,
  Moon,
  PiggyBank,
  Repeat,
  Search,
  Settings,
  Sun,
  Upload,
  Wallet,
  Wand2,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { post } from "@/lib/api";
import { DEMO } from "@/lib/demo";
import { cx, timeAgo } from "@/lib/format";
import { queryClient, useEvents, useMarkEventsRead, useMe } from "@/lib/queries";
import { CommandPalette } from "./CommandPalette";
import { Logo } from "./Logo";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/transactions", label: "Transactions", icon: ArrowDownUp },
  { to: "/accounts", label: "Accounts", icon: Wallet },
  { to: "/budgets", label: "Budgets", icon: PiggyBank },
  { to: "/subscriptions", label: "Subscriptions", icon: Repeat },
  { to: "/reports", label: "Reports", icon: ChartNoAxesCombined },
  { to: "/rules", label: "Rules", icon: Wand2 },
  { to: "/import", label: "Import", icon: Upload },
].filter((n) => !DEMO || n.to !== "/import");
const MOBILE = [NAV[0], NAV[1], NAV[3], NAV[5], { to: "/settings", label: "More", icon: Settings }];

export function useTheme() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  const toggle = () => {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem("tallied-theme", next ? "dark" : "light");
    setDark(next);
  };
  return { dark, toggle };
}

function Notifications() {
  const [open, setOpen] = useState(false);
  const { data: events } = useEvents();
  const markRead = useMarkEventsRead();
  const navigate = useNavigate();
  const unread = events?.filter((e) => !e.read_at).length ?? 0;
  return (
    <div className="relative">
      <button
        aria-label={`Notifications${unread ? ` (${unread} unread)` : ""}`}
        onClick={() => setOpen((o) => !o)}
        className="relative inline-flex size-9 items-center justify-center rounded-xl text-muted transition hover:bg-surface-2 hover:text-ink"
      >
        <Bell className="size-[18px]" />
        {unread > 0 && (
          <span className="absolute top-1.5 right-1.5 size-2 rounded-full bg-accent ring-2 ring-bg" />
        )}
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="animate-in absolute right-0 z-50 mt-2 w-[min(380px,calc(100vw-2rem))] overflow-hidden rounded-2xl border border-line bg-surface shadow-2xl">
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <span className="text-sm font-semibold">Notifications</span>
              {unread > 0 && (
                <button className="text-xs text-accent hover:underline" onClick={() => markRead.mutate(undefined)}>
                  Mark all read
                </button>
              )}
            </div>
            <ul className="max-h-[420px] overflow-y-auto">
              {!events?.length && <li className="px-4 py-8 text-center text-sm text-muted">All quiet.</li>}
              {events?.map((e) => (
                <li key={e.id}>
                  <button
                    className="flex w-full gap-3 px-4 py-3 text-left transition hover:bg-surface-2"
                    onClick={() => {
                      if (!e.read_at) markRead.mutate([e.id]);
                      setOpen(false);
                      if (e.link) navigate(e.link);
                    }}
                  >
                    <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", e.read_at ? "bg-transparent" : "bg-accent")} />
                    <span className="min-w-0">
                      <span className="block text-sm font-medium">{e.title}</span>
                      {e.body && <span className="block text-[13px] text-muted">{e.body}</span>}
                      <span className="mt-0.5 block text-xs text-faint">{timeAgo(e.created_at)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </div>
  );
}

export function Layout() {
  const { data: me } = useMe();
  const { dark, toggle } = useTheme();
  const [palette, setPalette] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      } else if (e.key === "/" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault();
        setPalette(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [location.pathname]);

  const logout = async () => {
    await post("/auth/logout").catch(() => {});
    queryClient.clear();
    navigate("/login");
  };

  return (
    <div className="min-h-dvh lg:pl-64">
      {/* Sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-line bg-surface/60 px-4 py-5 backdrop-blur-xl lg:flex">
        <div className="mb-8 px-2">
          <Logo />
        </div>
        <button
          onClick={() => setPalette(true)}
          className="mb-5 flex h-10 items-center gap-2 rounded-xl border border-line bg-surface-2 px-3 text-sm text-faint transition hover:text-muted"
        >
          <Search className="size-4" />
          Search…
          <kbd className="ml-auto rounded-md border border-line px-1.5 text-[11px]">⌘K</kbd>
        </button>
        <nav className="flex flex-1 flex-col gap-0.5">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cx(
                  "group flex h-10 items-center gap-3 rounded-xl px-3 text-sm font-medium transition",
                  isActive ? "bg-accent-soft text-accent" : "text-muted hover:bg-surface-2 hover:text-ink",
                )
              }
            >
              <Icon className="size-[18px]" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-4 border-t border-line pt-4">
          <NavLink
            to="/settings"
            className={({ isActive }) =>
              cx(
                "flex h-10 items-center gap-3 rounded-xl px-3 text-sm font-medium transition",
                isActive ? "bg-accent-soft text-accent" : "text-muted hover:bg-surface-2 hover:text-ink",
              )
            }
          >
            <Settings className="size-[18px]" /> Settings
          </NavLink>
          <div className="mt-3 flex items-center gap-2 px-3">
            <span className="min-w-0 flex-1 truncate text-xs text-faint">{me?.username}</span>
            <button onClick={toggle} aria-label="Toggle theme" className="rounded-lg p-1.5 text-muted hover:bg-surface-2">
              {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
            </button>
            {!DEMO && (
              <button onClick={logout} aria-label="Log out" className="rounded-lg p-1.5 text-muted hover:bg-surface-2">
                <LogOut className="size-4" />
              </button>
            )}
          </div>
        </div>
      </aside>

      {DEMO && (
        <p className="border-b border-accent/30 bg-accent-soft px-4 py-2 text-center text-[13px]">
          Demo with made-up data; changes aren't saved.{" "}
          <a href="../#install" className="font-medium text-accent hover:underline">
            Install it
          </a>
        </p>
      )}

      {/* Top bar */}
      <header className="sticky top-0 z-20 flex h-14 items-center gap-2 border-b border-line/60 bg-bg/75 px-4 backdrop-blur-xl sm:px-6 lg:px-10">
        <div className="lg:hidden">
          <Logo small />
        </div>
        <div className="flex-1" />
        <button
          onClick={() => setPalette(true)}
          aria-label="Search"
          className="inline-flex size-9 items-center justify-center rounded-xl text-muted hover:bg-surface-2 lg:hidden"
        >
          <Search className="size-[18px]" />
        </button>
        <button
          onClick={toggle}
          aria-label="Toggle theme"
          className="inline-flex size-9 items-center justify-center rounded-xl text-muted hover:bg-surface-2 lg:hidden"
        >
          {dark ? <Sun className="size-[18px]" /> : <Moon className="size-[18px]" />}
        </button>
        <Notifications />
      </header>

      <main className="mx-auto max-w-[1240px] px-4 pt-6 pb-28 sm:px-6 lg:px-10 lg:pt-10 lg:pb-16">
        <Outlet />
      </main>

      {/* Mobile tab bar */}
      <nav className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-surface/85 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl lg:hidden">
        {MOBILE.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cx("flex h-16 flex-col items-center justify-center gap-1 text-[11px] font-medium", isActive ? "text-accent" : "text-muted")
            }
          >
            <Icon className="size-5" />
            {label}
          </NavLink>
        ))}
      </nav>

      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </div>
  );
}
