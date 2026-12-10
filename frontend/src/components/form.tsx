import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";

export const inputCls = "focusable w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-[13.5px]";
/** Zelfde stijl met een eigen breedte (w-full uit inputCls zou anders winnen). */
export const inputW = (breedte: string) => inputCls.replace("w-full", breedte);

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="text-[12px] font-medium text-ink-soft">{label}</span>
      <div className="mt-1">{children}</div>
      {hint && <span className="mt-0.5 block text-[11.5px] text-muted">{hint}</span>}
    </label>
  );
}

export function PageTitle({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="font-display text-[24px] font-semibold tracking-tight text-ink">{title}</h1>
        {sub && <p className="mt-1 text-[13.5px] text-muted">{sub}</p>}
      </div>
      {right}
    </div>
  );
}

export function Fout({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div className="rounded-lg border border-[#f3cccc] bg-[#fdeaea] px-3 py-2 text-[13px] text-[#b83232]">
      {(error as Error).message}
    </div>
  );
}

export interface OrgUnit { id: number; parent_id: number | null; naam: string; code: string | null; level: string; begrootbaar: boolean }

/** Org-eenheden als ingesprongen lijst (boomvolgorde). */
export function useOrgBoom() {
  const q = useQuery<OrgUnit[]>({ queryKey: ["org-units"], queryFn: () => api.get("/api/org-units") });
  const units = q.data ?? [];
  const kinderen = new Map<number | null, OrgUnit[]>();
  units.forEach((u) => kinderen.set(u.parent_id, [...(kinderen.get(u.parent_id) ?? []), u]));
  const ids = new Set(units.map((u) => u.id));
  const uit: { unit: OrgUnit; diepte: number }[] = [];
  const loop = (p: number | null, d: number) => (kinderen.get(p) ?? []).forEach((u) => { uit.push({ unit: u, diepte: d }); loop(u.id, d + 1); });
  units.filter((u) => u.parent_id === null || !ids.has(u.parent_id)).forEach((r) => { uit.push({ unit: r, diepte: 0 }); loop(r.id, 1); });
  return uit;
}

export function OrgSelect({ value, onChange, leeg = "Hele organisatie" }: { value: number | null; onChange: (v: number | null) => void; leeg?: string }) {
  const boom = useOrgBoom();
  return (
    <select className={inputCls} value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="">{leeg}</option>
      {boom.map(({ unit, diepte }) => (
        <option key={unit.id} value={unit.id}>
          {"  ".repeat(diepte)}{unit.code ? `${unit.code} ` : ""}{unit.naam}
        </option>
      ))}
    </select>
  );
}

export const eur0 = (n: number | null | undefined) =>
  n === null || n === undefined ? "–" : new Intl.NumberFormat("nl-NL", { maximumFractionDigits: 0 }).format(Math.round(n));
export const datumNL = (iso: string | null | undefined) =>
  iso ? new Date(iso + (iso.length === 10 ? "T00:00:00" : "")).toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" }) : "–";
export const MAANDEN = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
export const periodeLabel = (p: string) => { const [j, m] = p.split("-"); return `${MAANDEN[Number(m) - 1]} ${j.slice(2)}`; };

export interface Rekening { id: number; nummer: string; omschrijving: string; type: string; group_id: number | null }

export function useRekeningen() {
  const q = useQuery<{ rekeningen: Rekening[] }>({ queryKey: ["rekeningschema"], queryFn: () => api.get("/api/rekeningschema") });
  return q.data?.rekeningen ?? [];
}

export function RekeningSelect({ value, onChange, leeg = "Kies rekening…", filter }: {
  value: number | null; onChange: (v: number | null) => void; leeg?: string; filter?: (r: Rekening) => boolean }) {
  const reks = useRekeningen().filter(filter ?? (() => true));
  return (
    <select className={inputCls} value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="">{leeg}</option>
      {reks.map((r) => <option key={r.id} value={r.id}>{r.nummer} {r.omschrijving}</option>)}
    </select>
  );
}
