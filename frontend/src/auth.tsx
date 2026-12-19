import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, Me, setCsrfToken, setUnauthorizedHandler, TOKEN_KEY, usesCookieSession } from "@/src/api";
import { queryClient } from "@/src/query-client";
import { setBrand } from "@/src/theme";
import { storage } from "@/src/utils/storage";

type Status = "loading" | "signedOut" | "signedIn";
export type SignupForm = { restaurant_name: string; owner_name: string; email: string; phone: string; city: string; password: string };
type SessionResponse = { access_token: string | null; csrf_token: string | null; user: Me };
type AuthValue = {
  status: Status;
  user: Me | null;
  login: (emailOrPhone: string, password: string, tenantSlug?: string) => Promise<Me>;
  signup: (form: SignupForm) => Promise<Me>;
  setPassword: (token: string, password: string) => Promise<Me>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<Me>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [user, setUser] = useState<Me | null>(null);

  const clear = useCallback(async () => {
    await storage.secureRemove(TOKEN_KEY);
    setCsrfToken(null);
    // Keep the customer (public QR) queries; they don't depend on a staff session.
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "public" });
    setUser(null);
    setStatus("signedOut");
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => void clear());
    (async () => {
      if (usesCookieSession) {
        // Remove any token an older build stored in browser storage; the cookie is the session now.
        await storage.secureRemove(TOKEN_KEY);
        try {
          const me = await api<Me>("/me");
          setCsrfToken(me.csrf_token ?? null);
          setUser(me);
          setStatus("signedIn");
        } catch {
          setStatus("signedOut");
        }
        return;
      }
      const token = await storage.secureGet<string | null>(TOKEN_KEY, null);
      if (!token) return setStatus("signedOut");
      try {
        setUser(await api<Me>("/me"));
        setStatus("signedIn");
      } catch {
        await clear();
      }
    })();
    return () => setUnauthorizedHandler(null);
  }, [clear]);

  // Login and sign-up both return a session: HttpOnly cookie + CSRF secret on web, bearer token on phones.
  const startSession = useCallback(async (res: SessionResponse) => {
    if (usesCookieSession) setCsrfToken(res.csrf_token);
    else if (res.access_token) await storage.secureSet(TOKEN_KEY, res.access_token);
    setUser(res.user);
    setStatus("signedIn");
    return res.user;
  }, []);

  const login = useCallback(async (emailOrPhone: string, password: string, tenantSlug?: string) => {
    const id = emailOrPhone.trim();
    const res = await api<SessionResponse>("/auth/login", {
      method: "POST",
      body: {
        ...(id.includes("@") ? { email: id } : { phone: id }), // USR-03: email or mobile number
        password,
        tenant_slug: tenantSlug?.trim().toLowerCase() || null,
        mode: usesCookieSession ? "cookie" : "bearer",
      },
    });
    return startSession(res);
  }, [startSession]);

  const signup = useCallback(async (form: SignupForm) => {
    const res = await api<SessionResponse>("/auth/signup", {
      method: "POST",
      body: { ...form, email: form.email.trim(), mode: usesCookieSession ? "cookie" : "bearer" },
    });
    return startSession(res);
  }, [startSession]);

  // S2: set a password from a one-time link, or change it while signed in. Both start a fresh session
  // (every older session of this person is signed out by the server).
  const setPassword = useCallback(async (token: string, password: string) => {
    const res = await api<SessionResponse>("/auth/set-password", {
      method: "POST", body: { token, password, mode: usesCookieSession ? "cookie" : "bearer" },
    });
    return startSession(res);
  }, [startSession]);

  const changePassword = useCallback(async (currentPassword: string, newPassword: string) => {
    const res = await api<SessionResponse>("/auth/change-password", {
      method: "POST", body: { current_password: currentPassword, new_password: newPassword },
    });
    return startSession(res);
  }, [startSession]);

  // Apply the tenant's colour + font everywhere as soon as we know who is signed in.
  useEffect(() => setBrand(user?.tenant_theme), [user]);

  const refresh = useCallback(async () => {
    setUser(await api<Me>("/me"));
  }, []);

  const logout = useCallback(async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } catch {
      // Stateless JWT: discarding the token locally is enough.
    }
    await clear();
  }, [clear]);

  const value = useMemo(
    () => ({ status, user, login, signup, setPassword, changePassword, logout, refresh }),
    [status, user, login, signup, setPassword, changePassword, logout, refresh],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
