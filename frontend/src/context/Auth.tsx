import { createContext, useCallback, useContext, useEffect, useMemo, useState, ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, setUnauthorizedHandler, tokenStore } from "../services/api";
import type { ClientBrief, Me } from "../types/api";

interface AuthState {
  me: Me | null; loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (p: { email: string; password: string; full_name: string; firm_name?: string; invite_token?: string }) => Promise<void>;
  logout: () => void; refresh: () => Promise<void>;
  activeClient: ClientBrief | null; setActiveClientId: (id: string | null) => void;
  firmRole: string | null; canManage: boolean;
}
const Ctx = createContext<AuthState>(null as unknown as AuthState);
export const useAuth = () => useContext(Ctx);
const ACTIVE_KEY = "pd.activeClient";

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState<boolean>(!!tokenStore.get());
  const [activeId, setActive] = useState<string | null>(localStorage.getItem(ACTIVE_KEY));

  const hardReset = useCallback(() => { tokenStore.clear(); localStorage.removeItem(ACTIVE_KEY); setMe(null); setActive(null); qc.clear(); }, [qc]);

  const refresh = useCallback(async () => {
    const r = await api.get<Me>("/api/auth/me");
    setMe(r.data);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(hardReset);
    if (tokenStore.get()) refresh().catch(() => hardReset()).finally(() => setLoading(false));
    return () => setUnauthorizedHandler(null);
  }, [hardReset, refresh]);

  const login = async (email: string, password: string) => {
    const r = await api.post("/api/auth/login", { email, password });
    tokenStore.set(r.data.access_token); qc.clear(); await refresh();
  };
  const register: AuthState["register"] = async (p) => {
    const r = await api.post("/api/auth/register", p);
    tokenStore.set(r.data.access_token); qc.clear(); await refresh();
  };
  const logout = () => { api.post("/api/auth/logout").catch(() => {}); hardReset(); };

  // Switching workspace drops every cached query so no other client's data can linger on screen.
  const setActiveClientId = (id: string | null) => {
    if (id) localStorage.setItem(ACTIVE_KEY, id); else localStorage.removeItem(ACTIVE_KEY);
    setActive(id); qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
  };

  const value = useMemo<AuthState>(() => {
    const activeClient = me?.clients.find((c) => c.id === activeId) ?? null;
    const firmRole = me?.firms[0]?.role ?? null;
    return { me, loading, login, register, logout, refresh, activeClient, setActiveClientId, firmRole,
      canManage: firmRole === "owner" || firmRole === "admin" };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [me, loading, activeId]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
