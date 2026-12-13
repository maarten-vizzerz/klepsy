import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "./api";

export interface User {
  id: number;
  email: string;
  naam: string;
  role: string;
  totp_enabled: boolean;
  moet_wachtwoord_wijzigen: boolean;
  moet_2fa_instellen: boolean;
  twee_factor_verplicht: boolean;
}

interface AuthState {
  user: User | null;
  loading: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
  setUser: (u: User | null) => void;
}

const Ctx = createContext<AuthState>(null as any);
export const useAuth = () => useContext(Ctx);

export const ROLE_LABEL: Record<string, string> = {
  BESTUURDER: "Bestuurder",
  DIRECTEUR: "Directeur",
  HR: "HR-medewerker",
  CONTROLLER: "Controller",
  TOEZICHTHOUDER: "Toezichthouder",
  ADMINISTRATEUR: "Administrateur",
  BEHEERDER: "Beheerder",
};

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = async () => {
    try {
      const u = await api.get("/api/auth/me");
      setUser(u);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  const logout = async () => {
    await api.post("/api/auth/logout");
    setUser(null);
  };

  useEffect(() => {
    refresh();
    // api.ts meldt een verplichting of een beëindigde sessie: status opnieuw ophalen
    const opnieuw = () => { refresh(); };
    window.addEventListener("klepsy:auth", opnieuw);
    return () => window.removeEventListener("klepsy:auth", opnieuw);
  }, []);

  return <Ctx.Provider value={{ user, loading, refresh, logout, setUser }}>{children}</Ctx.Provider>;
}
