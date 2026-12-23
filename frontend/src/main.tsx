import "./index.css";
import { QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, HashRouter, Navigate, Route, Routes, useNavigate } from "react-router";
import { Layout } from "@/components/Layout";
import { ToastProvider } from "@/components/toast";
import { Spinner } from "@/components/ui";
import { DEMO } from "@/lib/demo";
import { queryClient, useMe } from "@/lib/queries";
import Dashboard from "@/pages/Dashboard";
import Login from "@/pages/Login";
import Transactions from "@/pages/Transactions";

// Less-visited screens load on demand.
const Duplicates = lazy(() => import("@/pages/Duplicates"));
const Accounts = lazy(() => import("@/pages/Accounts"));
const AccountDetail = lazy(() => import("@/pages/AccountDetail"));
const Budgets = lazy(() => import("@/pages/Budgets"));
const Subscriptions = lazy(() => import("@/pages/Subscriptions"));
const Reports = lazy(() => import("@/pages/Reports"));
const Rules = lazy(() => import("@/pages/Rules"));
const Import = lazy(() => import("@/pages/Import"));
const Authorize = lazy(() => import("@/pages/Authorize"));
const Settings = lazy(() => import("@/pages/Settings"));

function Loading() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center">
      <Spinner />
    </div>
  );
}

function RequireAuth() {
  const me = useMe();
  const navigate = useNavigate();
  useEffect(() => {
    const onUnauthorized = () => navigate("/login", { replace: true });
    window.addEventListener("tallied:unauthorized", onUnauthorized);
    return () => window.removeEventListener("tallied:unauthorized", onUnauthorized);
  }, [navigate]);
  if (me.isPending) return <div className="flex min-h-dvh items-center justify-center"><Spinner /></div>;
  if (me.isError) return <Navigate to="/login" replace />;
  return <Layout />;
}

function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/login" element={DEMO ? <Navigate to="/" replace /> : <Login />} />
        {!DEMO && <Route path="/oauth/authorize" element={<Authorize />} />}
        <Route element={<RequireAuth />}>
          <Route index element={<Dashboard />} />
          <Route path="transactions" element={<Transactions />} />
          <Route path="transactions/:id" element={<Transactions />} />
          <Route path="duplicates" element={<Duplicates />} />
          <Route path="accounts" element={<Accounts />} />
          <Route path="accounts/:id" element={<AccountDetail />} />
          <Route path="budgets" element={<Budgets />} />
          <Route path="subscriptions" element={<Subscriptions />} />
          <Route path="subscriptions/:id" element={<Subscriptions />} />
          <Route path="reports" element={<Reports />} />
          <Route path="rules" element={<Rules />} />
          <Route path="import" element={DEMO ? <Navigate to="/" replace /> : <Import />} />
          <Route path="settings/:section?" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
}

// The demo is a static page: no server to load the data from, or to answer deep links.
if (import.meta.env.MODE === "demo") await (await import("@/demo/backend")).start();
const Router = DEMO ? HashRouter : BrowserRouter;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <Router>
          <App />
        </Router>
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
);
