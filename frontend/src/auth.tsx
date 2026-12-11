import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, Me, setCsrfToken, setUnauthorizedHandler, TOKEN_KEY, usesCookieSession } from "@/src/api";
import { queryClient } from "@/src/query-client";
import { setBrand } from "@/src/theme";
import { storage } from "@/src/utils/storage";

type Status = "loading" | "signedOut" | "signedIn";
type AuthValue = {
  status: Status;
  user: Me | null;
  login: (email: string, password: string, tenantSlug?: string) => Promise<Me>;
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

  const login = useCallback(async (email: string, password: string, tenantSlug?: string) => {
    const res = await api<{ access_token: string | null; csrf_token: string | null; user: Me }>("/auth/login", {
      method: "POST",
      body: {
        email: email.trim(),
        password,
        tenant_slug: tenantSlug?.trim().toLowerCase() || null,
        mode: usesCookieSession ? "cookie" : "bearer",
      },
    });
    if (usesCookieSession) setCsrfToken(res.csrf_token);
    else if (res.access_token) await storage.secureSet(TOKEN_KEY, res.access_token);
    setUser(res.user);
    setStatus("signedIn");
    return res.user;
  }, []);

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

  const value = useMemo(() => ({ status, user, login, logout, refresh }), [status, user, login, logout, refresh]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
