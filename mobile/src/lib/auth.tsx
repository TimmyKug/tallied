// Sign-in state. The phone signs in with username and password once, creates an API token
// with the "admin" scope named after the device, keeps only that token (in the platform
// keystore) and ends the cookie session. Revoke it under Settings → API tokens.

import * as Device from "expo-device";
import * as LocalAuthentication from "expo-local-authentication";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { AppState, Platform } from "react-native";
import { api, ApiError, configureApi } from "./api";
import { normaliseServer } from "./format";
import { queryClient } from "./queries";
import { getPref, getSecret, setPref, setSecret } from "./storage";
import type { User } from "./types";

/**
 * "locked": started locked, nothing is mounted yet. "relocked": locked while in use; the open
 * screens stay mounted under the lock screen, so unlocking returns to them.
 */
type Status = "loading" | "signedOut" | "locked" | "relocked" | "signedIn";

type AuthCtx = {
  status: Status;
  server: string;
  lockEnabled: boolean;
  /** Checks the address answers like a Tallied server; returns whether sign-up is open. */
  probe: (server: string) => Promise<{ server: string; signupOpen: boolean; hasUsers: boolean }>;
  signIn: (server: string, username: string, password: string) => Promise<void>;
  signUp: (server: string, username: string, password: string, name: string) => Promise<void>;
  signOut: () => Promise<void>;
  unlock: () => Promise<boolean>;
  setLockEnabled: (on: boolean) => Promise<boolean>;
};

const Ctx = createContext<AuthCtx | null>(null);

/** How long the app may sit in the background before it asks to be unlocked again. */
const LOCK_AFTER_MS = 60_000;

function deviceName() {
  const model = Device.modelName || (Platform.OS === "ios" ? "iPhone" : Platform.OS === "android" ? "Android" : "Browser");
  return `Tallied app · ${model}`.slice(0, 100);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [server, setServer] = useState("");
  const [lockEnabled, setLock] = useState(false);
  const backgroundSince = useRef<number | null>(null);

  const forget = useCallback(async () => {
    await setSecret("token", null);
    await setSecret("tokenId", null);
    configureApi(server, null);
    queryClient.clear();
    setStatus("signedOut");
  }, [server]);

  // Restore the session on start.
  useEffect(() => {
    (async () => {
      const [s, token, lock] = await Promise.all([getPref("server"), getSecret("token"), getPref("lock")]);
      setServer(s ?? "");
      setLock(lock === "1");
      if (s && token) {
        configureApi(s, token, () => {
          // Token revoked or expired: back to the sign-in screen.
          setSecret("token", null);
          queryClient.clear();
          setStatus("signedOut");
        });
        setStatus(lock === "1" && Platform.OS !== "web" ? "locked" : "signedIn");
      } else {
        configureApi(s ?? "", null);
        setStatus("signedOut");
      }
    })();
  }, []);

  // Lock again after some time in the background.
  useEffect(() => {
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "background") backgroundSince.current = Date.now();
      if (state === "active") {
        const since = backgroundSince.current;
        backgroundSince.current = null;
        if (lockEnabled && since && Date.now() - since > LOCK_AFTER_MS) {
          setStatus((s) => (s === "signedIn" ? "relocked" : s));
        }
      }
    });
    return () => sub.remove();
  }, [lockEnabled]);

  const probe = useCallback(async (input: string) => {
    const s = normaliseServer(input);
    if (!s) throw new ApiError(0, "Enter your server's address.");
    const st = await api<{ has_users: boolean; signup_open: boolean }>("GET", "/auth/status", { server: s, token: null });
    return { server: s, signupOpen: st.signup_open, hasUsers: st.has_users };
  }, []);

  const finish = useCallback(async (s: string) => {
    // We have a cookie session now; trade it for a token and end the session.
    const created = await api<{ id: number; token: string }>("POST", "/auth/tokens", {
      server: s,
      token: null,
      cookies: true,
      json: { name: deviceName(), scopes: ["admin"] },
    });
    await api("POST", "/auth/logout", { server: s, token: null, cookies: true }).catch(() => {});
    await setPref("server", s);
    await setSecret("token", created.token);
    await setSecret("tokenId", String(created.id));
    setServer(s);
    configureApi(s, created.token, () => {
      setSecret("token", null);
      queryClient.clear();
      setStatus("signedOut");
    });
    queryClient.clear();
    setStatus("signedIn");
  }, []);

  const signIn = useCallback(
    async (input: string, username: string, password: string) => {
      const s = normaliseServer(input);
      await api<User>("POST", "/auth/login", { server: s, token: null, cookies: true, json: { username: username.trim(), password } });
      await finish(s);
    },
    [finish],
  );

  const signUp = useCallback(
    async (input: string, username: string, password: string, name: string) => {
      const s = normaliseServer(input);
      await api<User>("POST", "/auth/signup", { server: s, token: null, cookies: true, json: { username: username.trim(), password, name } });
      await finish(s);
    },
    [finish],
  );

  const signOut = useCallback(async () => {
    const id = await getSecret("tokenId");
    if (id) await api("DELETE", `/auth/tokens/${id}`).catch(() => {});
    await forget();
  }, [forget]);

  const authenticate = async () => {
    const r = await LocalAuthentication.authenticateAsync({ promptMessage: "Unlock Tallied", cancelLabel: "Cancel" });
    return r.success;
  };

  const unlock = useCallback(async () => {
    const ok = await authenticate();
    if (ok) setStatus("signedIn");
    return ok;
  }, []);

  const setLockEnabled = useCallback(async (on: boolean) => {
    if (on) {
      const has = (await LocalAuthentication.hasHardwareAsync()) && (await LocalAuthentication.isEnrolledAsync());
      const level = await LocalAuthentication.getEnrolledLevelAsync();
      if (!has && level === LocalAuthentication.SecurityLevel.NONE) {
        throw new Error("Set up a screen lock or fingerprint on this phone first.");
      }
      if (!(await authenticate())) return false;
    }
    await setPref("lock", on ? "1" : null);
    setLock(on);
    return true;
  }, []);

  const value = useMemo(
    () => ({ status, server, lockEnabled, probe, signIn, signUp, signOut, unlock, setLockEnabled }),
    [status, server, lockEnabled, probe, signIn, signUp, signOut, unlock, setLockEnabled],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside AuthProvider");
  return c;
}
