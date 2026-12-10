import { Fragment, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { datumNL, eur0, Field, Fout, inputCls, OrgSelect, PageTitle, RekeningSelect, useRekeningen } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty, Spinner } from "../components/ui";
import { confirmEn } from "./Prognoses";

interface Mutatie { id: number; bankrekening_id: number; boekdatum: string; bedrag: number; tegenrekening_iban: string | null;
  tegenpartij_naam: string | null; omschrijving: string | null; account_id: number | null; org_unit_id: number | null;
  open_post_id: number | null; verplichting_id: number | null; classificatieregel_id: number | null; classificatie_bron: string }
interface Regel { id: number; naam: string; prioriteit: number; actief: boolean; tegenrekening_iban: string | null;
  tegenpartij_bevat: string | null; omschrijving_regex: string | null; bedrag_min: number | null; bedrag_max: number | null;
  account_id: number | null; org_unit_id: number | null }

const BRON: Record<string, { label: string; tone: "good" | "info" | "warn" | "brand" | "neutral" }> = {
  REGEL: { label: "regel/match", tone: "info" }, GROOTBOEK: { label: "grootboek", tone: "brand" },
  ADMINISTRATIE: { label: "administratie", tone: "brand" },
  HANDMATIG: { label: "handmatig", tone: "good" }, ONBEKEND: { label: "onbekend", tone: "warn" },
};

function Classificeer({ m, onKlaar }: { m: Mutatie; onKlaar: () => void }) {
  const [acc, setAcc] = useState<number | null>(m.account_id);
  const [org, setOrg] = useState<number | null>(m.org_unit_id);
  const [regel, setRegel] = useState(true);
  const s = useMutation({ mutationFn: () => api.put(`/api/realisatie/mutaties/${m.id}`, { account_id: acc, org_unit_id: org, maak_regel: regel }), onSuccess: onKlaar });
  return (
    <div className="flex flex-wrap items-center gap-2 py-1">
      <div className="w-72"><RekeningSelect value={acc} onChange={setAcc} /></div>
      <div className="w-56"><OrgSelect value={org} onChange={setOrg} leeg="Geen kostenplaats" /></div>
      <label className="flex items-center gap-1 text-[12px]"><input type="checkbox" checked={regel} onChange={(e) => setRegel(e.target.checked)} /> als regel onthouden</label>
      <Button size="sm" disabled={!acc || s.isPending} onClick={() => s.mutate()}>Opslaan</Button>
      <Fout error={s.error} />
    </div>
  );
}

function Werklijst() {
  const qc = useQueryClient();
  const [alleenOnbekend, setAlleen] = useState(true);
  const [open, setOpen] = useState<number | null>(null);
  const reks = new Map(useRekeningen().map((r) => [r.id, `${r.nummer} ${r.omschrijving}`]));
  const q = useQuery<{ tellingen: Record<string, number>; mutaties: Mutatie[] }>({
    queryKey: ["mutaties", alleenOnbekend], queryFn: () => api.get(`/api/realisatie/mutaties?alleen_onbekend=${alleenOnbekend}`) });
  const match = useMutation({ mutationFn: () => api.post("/api/realisatie/matchen"), onSuccess: () => qc.invalidateQueries({ queryKey: ["mutaties"] }) });
  return (
    <Card>
      <CardHeader title="Bankmutaties" sub={q.data ? Object.entries(q.data.tellingen).map(([k, v]) => `${BRON[k]?.label ?? k}: ${v}`).join(" · ") : ""}
        right={<div className="flex items-center gap-3">
          <label className="flex items-center gap-1 text-[12.5px]"><input type="checkbox" checked={alleenOnbekend} onChange={(e) => setAlleen(e.target.checked)} /> alleen werklijst (onbekend)</label>
          <Button size="sm" variant="outline" onClick={() => match.mutate()}>{match.isPending ? "Matchen…" : "Opnieuw matchen"}</Button></div>} />
      {q.isLoading ? <div className="px-5"><Spinner /></div> : !q.data?.mutaties.length ? <div className="p-5"><Empty>{alleenOnbekend ? "De werklijst is leeg." : "Nog geen bankmutaties."}</Empty></div> : (
        <table className="w-full text-[12.5px]">
          <thead className="text-left text-muted"><tr><th className="px-5 py-2 font-medium">Datum</th><th className="font-medium">Tegenpartij</th>
            <th className="font-medium">Omschrijving</th><th className="text-right font-medium">Bedrag</th><th className="pl-4 font-medium">Classificatie</th><th /></tr></thead>
          <tbody>
            {q.data.mutaties.map((m) => (
              <Fragment key={m.id}>
                <tr className="border-t border-line align-top">
                  <td className="whitespace-nowrap px-5 py-2">{datumNL(m.boekdatum)}</td>
                  <td className="max-w-[200px]"><div className="truncate">{m.tegenpartij_naam}</div><div className="truncate font-mono text-[11px] text-muted">{m.tegenrekening_iban}</div></td>
                  <td className="max-w-[320px] truncate text-ink-soft">{m.omschrijving}</td>
                  <td className={`text-right tnum font-medium ${m.bedrag > 0 ? "text-good" : ""}`}>{eur0(m.bedrag)}</td>
                  <td className="pl-4"><Badge tone={BRON[m.classificatie_bron]?.tone ?? "neutral"}>{BRON[m.classificatie_bron]?.label}</Badge>
                    {m.open_post_id && <span className="ml-1 text-muted">open post #{m.open_post_id}</span>}
                    {m.verplichting_id && <span className="ml-1 text-muted">verplichting #{m.verplichting_id}</span>}
                    {m.account_id && <div className="text-[11.5px] text-ink-soft">{reks.get(m.account_id)}</div>}</td>
                  <td className="pr-5 text-right"><Button size="sm" variant="ghost" onClick={() => setOpen(open === m.id ? null : m.id)}>{open === m.id ? "Sluit" : "Classificeer"}</Button></td>
                </tr>
                {open === m.id && <tr><td /><td colSpan={5} className="pb-2"><Classificeer m={m} onKlaar={() => { setOpen(null); qc.invalidateQueries({ queryKey: ["mutaties"] }); qc.invalidateQueries({ queryKey: ["regels"] }); }} /></td></tr>}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function Imports() {
  const qc = useQueryClient();
  const banken = useQuery<{ id: number; naam: string; iban: string }[]>({ queryKey: ["bank"], queryFn: () => api.get("/api/bank/rekeningen") });
  const batches = useQuery<{ id: number; bron: string; bestandsnaam: string; status: string; aantal_regels: number; created_at: string }[]>({
    queryKey: ["batches"], queryFn: () => api.get("/api/realisatie/batches") });
  const [bank, setBank] = useState<File | null>(null);
  const [bid, setBid] = useState<number | null>(null);
  const [gb, setGb] = useState<File | null>(null);
  const [res, setRes] = useState<any>(null);
  const klaar = (r: any) => { setRes(r); qc.invalidateQueries(); };
  const upload = (pad: string, f: File, extra: Record<string, string> = {}) => {
    const fd = new FormData(); fd.append("file", f); Object.entries(extra).forEach(([k, v]) => fd.append(k, v));
    return fetch(pad, { method: "POST", credentials: "include", body: fd }).then(async (r) => { const j = await r.json(); if (!r.ok) throw new Error(j.detail ?? r.statusText); return j; });
  };
  const ib = useMutation({ mutationFn: () => upload("/api/realisatie/bank/import", bank!, bid ? { bankrekening_id: String(bid) } : {}), onSuccess: klaar });
  const ig = useMutation({ mutationFn: () => upload("/api/realisatie/grootboek/import", gb!), onSuccess: klaar });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/api/realisatie/batches/${id}`), onSuccess: () => qc.invalidateQueries() });
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card>
        <CardHeader title="Bankafschrift" sub="CAMT.053 (.xml) of CSV. Dubbele mutaties worden overgeslagen; eindsaldi worden vastgelegd." />
        <div className="space-y-3 p-5">
          <input type="file" accept=".xml,.053,.csv,.txt" className="text-[13px]" onChange={(e) => setBank(e.target.files?.[0] ?? null)} />
          <Field label="Bankrekening (alleen voor CSV zonder IBAN-kolom)">
            <select className={inputCls} value={bid ?? ""} onChange={(e) => setBid(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Uit het bestand</option>{banken.data?.map((b) => <option key={b.id} value={b.id}>{b.naam}</option>)}</select>
          </Field>
          <Button size="sm" disabled={!bank || ib.isPending} onClick={() => ib.mutate()}>Importeren</Button>
          <Fout error={ib.error} />
        </div>
      </Card>
      <Card>
        <CardHeader title="Grootboekmutaties" sub="CSV/Excel: boekdatum, grootboek, bedrag (debet +) of debet/credit, kostenplaats, dagboek, boekstuk, omschrijving." />
        <div className="space-y-3 p-5">
          <input type="file" accept=".xlsx,.csv" className="text-[13px]" onChange={(e) => setGb(e.target.files?.[0] ?? null)} />
          <Button size="sm" disabled={!gb || ig.isPending} onClick={() => ig.mutate()}>Importeren</Button>
          <Fout error={ig.error} />
        </div>
      </Card>
      <Card>
        <CardHeader title="Resultaat" />
        <div className="p-5 text-[12.5px]">
          {!res ? <p className="text-muted">Nog niets geïmporteerd in deze sessie.</p> : (
            <>
              {res.geimporteerd === false && <p className="mb-2"><Badge tone="bad">niet geïmporteerd</Badge> {res.aantal_fouten} fouten</p>}
              <pre className="whitespace-pre-wrap rounded-lg bg-plane p-3">{JSON.stringify({ ...res, fouten: res.fouten?.slice(0, 10) }, null, 2)}</pre>
            </>
          )}
        </div>
      </Card>
      <Card className="lg:col-span-3">
        <CardHeader title="Importgeschiedenis" sub="Een import terugdraaien verwijdert de mutaties/posten van die import." />
        <table className="w-full text-[12.5px]">
          <tbody>{batches.data?.map((b) => (
            <tr key={b.id} className="border-t border-line"><td className="px-5 py-1.5">{b.created_at?.slice(0, 16).replace("T", " ")}</td><td><Badge>{b.bron.toLowerCase()}</Badge></td>
              <td>{b.bestandsnaam}</td><td className="text-muted">{b.status}</td><td className="tnum">{b.aantal_regels} regels</td>
              <td className="pr-5 text-right">{["BANK", "GROOTBOEK", "OPEN_POSTEN"].includes(b.bron) &&
                <Button size="sm" variant="ghost" onClick={() => confirmEn(`Import "${b.bestandsnaam}" terugdraaien?`, () => del.mutate(b.id))}>Terugdraaien</Button>}</td></tr>
          ))}</tbody>
        </table>
      </Card>
    </div>
  );
}

const LEEG_REGEL = { naam: "", prioriteit: 100, tegenrekening_iban: "", tegenpartij_bevat: "", omschrijving_regex: "", bedrag_min: "", bedrag_max: "", account_id: null as number | null, org_unit_id: null as number | null };

function Regels() {
  const qc = useQueryClient();
  const q = useQuery<Regel[]>({ queryKey: ["regels"], queryFn: () => api.get("/api/realisatie/regels") });
  const reks = new Map(useRekeningen().map((r) => [r.id, `${r.nummer} ${r.omschrijving}`]));
  const [f, setF] = useState(LEEG_REGEL);
  const n = (v: string) => (v === "" ? null : v);
  const maak = useMutation({ mutationFn: () => api.post("/api/realisatie/regels", { ...f, tegenrekening_iban: n(f.tegenrekening_iban),
    tegenpartij_bevat: n(f.tegenpartij_bevat), omschrijving_regex: n(f.omschrijving_regex), bedrag_min: n(f.bedrag_min), bedrag_max: n(f.bedrag_max) }),
    onSuccess: () => { setF(LEEG_REGEL); qc.invalidateQueries({ queryKey: ["regels"] }); } });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/api/realisatie/regels/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["regels"] }) });
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader title="Classificatieregels" sub="Laagste prioriteit eerst; de eerste passende regel wint. Matching op open posten, verplichtingen en grootboek gaat vóór." />
        <table className="w-full text-[12.5px]">
          <thead className="text-left text-muted"><tr><th className="px-5 py-2 font-medium">Prio</th><th className="font-medium">Naam</th><th className="font-medium">Criteria</th><th className="font-medium">Wordt</th><th /></tr></thead>
          <tbody>{q.data?.map((r) => (
            <tr key={r.id} className="border-t border-line"><td className="px-5 py-1.5 tnum">{r.prioriteit}</td><td>{r.naam}</td>
              <td className="text-ink-soft">{[r.tegenrekening_iban && `IBAN ${r.tegenrekening_iban}`, r.tegenpartij_bevat && `naam ∋ "${r.tegenpartij_bevat}"`,
                r.omschrijving_regex && `/${r.omschrijving_regex}/`, r.bedrag_min !== null && `≥ ${r.bedrag_min}`, r.bedrag_max !== null && `≤ ${r.bedrag_max}`].filter(Boolean).join(" · ")}</td>
              <td>{r.account_id ? reks.get(r.account_id) : "–"}</td>
              <td className="pr-5 text-right"><Button size="sm" variant="ghost" onClick={() => del.mutate(r.id)}>✕</Button></td></tr>
          ))}</tbody>
        </table>
      </Card>
      <Card>
        <CardHeader title="Nieuwe regel" />
        <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
          <Field label="Naam"><input className={inputCls} required value={f.naam} onChange={(e) => setF({ ...f, naam: e.target.value })} /></Field>
          <Field label="Prioriteit"><input type="number" className={inputCls} value={f.prioriteit} onChange={(e) => setF({ ...f, prioriteit: Number(e.target.value) })} /></Field>
          <Field label="Tegenrekening (IBAN)"><input className={inputCls} value={f.tegenrekening_iban} onChange={(e) => setF({ ...f, tegenrekening_iban: e.target.value })} /></Field>
          <Field label="Tegenpartij bevat"><input className={inputCls} value={f.tegenpartij_bevat} onChange={(e) => setF({ ...f, tegenpartij_bevat: e.target.value })} /></Field>
          <Field label="Omschrijving (regex)"><input className={inputCls} value={f.omschrijving_regex} onChange={(e) => setF({ ...f, omschrijving_regex: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Bedrag ≥"><input className={inputCls} value={f.bedrag_min} onChange={(e) => setF({ ...f, bedrag_min: e.target.value })} /></Field>
            <Field label="Bedrag ≤"><input className={inputCls} value={f.bedrag_max} onChange={(e) => setF({ ...f, bedrag_max: e.target.value })} /></Field>
          </div>
          <Field label="Grootboekrekening"><RekeningSelect value={f.account_id} onChange={(v) => setF({ ...f, account_id: v })} /></Field>
          <Field label="Kostenplaats"><OrgSelect value={f.org_unit_id} onChange={(v) => setF({ ...f, org_unit_id: v })} leeg="Geen" /></Field>
          <Fout error={maak.error || del.error} />
          <Button type="submit">Toevoegen</Button>
        </form>
      </Card>
    </div>
  );
}

export default function Realisatie() {
  const [tab, setTab] = useState<"werklijst" | "import" | "regels">("werklijst");
  return (
    <>
      <PageTitle title="Bank & realisatie" sub="Bankmutaties worden gematcht op open posten, verplichtingen, grootboek en regels; de rest staat op de werklijst." />
      <div className="mb-4 flex gap-1">
        {([["werklijst", "Werklijst"], ["import", "Importeren"], ["regels", "Classificatieregels"]] as const).map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`focusable rounded-lg px-3 py-1.5 text-[13px] ${tab === k ? "bg-surface font-medium text-ink shadow-sm" : "text-ink-soft hover:bg-surface/60"}`}>{l}</button>
        ))}
      </div>
      {tab === "werklijst" ? <Werklijst /> : tab === "import" ? <Imports /> : <Regels />}
    </>
  );
}
