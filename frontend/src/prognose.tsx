import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export interface Prognose {
  id: number;
  naam: string;
  budget_version_id: number;
  peildatum: string;
  einddatum: string;
  horizon_maanden: number;
  status: "CONCEPT" | "DEFINITIEF";
  berekend_op: string | null;
  meldingen: number;
  regels: number | null;
  weken_detail: number;
  scenario_id: number | null;
  inhaal: boolean;
  vervallen_open_post_dagen: number;
  netting: { begroot: number; opgemaakt: Record<string, number>; vervallen: number; ingehaald: number; open_posten: number;
    open_posten_bedrag: number; verplichtingstermijnen: number; realisatie_mutaties: number } | null;
}

interface State {
  prognoses: Prognose[];
  huidig: Prognose | null;
  kies: (id: number) => void;
  orgUnitId: number | null;
  setOrgUnitId: (id: number | null) => void;
}

const Ctx = createContext<State>(null as any);
export const usePrognose = () => useContext(Ctx);

const SLEUTEL = "klepsy.prognose";
const lees = () => { try { return Number(localStorage.getItem(SLEUTEL)) || null; } catch { return null; } };

export function PrognoseProvider({ children }: { children: ReactNode }) {
  const q = useQuery<Prognose[]>({ queryKey: ["prognoses"], queryFn: () => api.get("/api/prognoses") });
  const [id, setId] = useState<number | null>(lees);
  const [orgUnitId, setOrgUnitId] = useState<number | null>(null);
  const prognoses = q.data ?? [];
  const huidig = prognoses.find((p) => p.id === id) ?? prognoses[0] ?? null;
  useEffect(() => {
    if (huidig) try { localStorage.setItem(SLEUTEL, String(huidig.id)); } catch { /* geen opslag */ }
  }, [huidig?.id]);
  return (
    <Ctx.Provider value={{ prognoses, huidig, kies: setId, orgUnitId, setOrgUnitId }}>{children}</Ctx.Provider>
  );
}
