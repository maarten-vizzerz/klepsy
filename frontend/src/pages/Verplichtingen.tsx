import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { datumNL, eur0, Field, Fout, inputCls, OrgSelect, PageTitle, RekeningSelect, useRekeningen } from "../components/form";
import { Badge, Button, Card, CardHeader, Drawer, Empty } from "../components/ui";
import { confirmEn } from "./Prognoses";

interface V { id: number; naam: string; relatie_naam: string | null; tegenrekening_iban: string | null; account_id: number; org_unit_id: number | null;
  patroon_id: number | null; termijnbedrag: number; startdatum: string; einddatum: string | null; verwacht_jaarbedrag: number | null;
  indexatie_pct: number; indexatiemaand: number | null; vervangt_begroting: boolean; actief: boolean }

const LEEG = { naam: "", relatie_naam: "", tegenrekening_iban: "", account_id: null as number | null, org_unit_id: null as number | null,
  patroon_id: "" as string | number, termijnbedrag: "", startdatum: "", einddatum: "", verwacht_jaarbedrag: "", indexatie_pct: "0",
  indexatiemaand: "", vervangt_begroting: true };

/** Looptijd-tijdlijn: één balk per contract over een gedeelde tijdas (HTML, geen grafiekbibliotheek nodig). */
function Tijdlijn({ items, onKies }: { items: V[]; onKies: (v: V) => void }) {
  if (!items.length) return null;
  const t = (s: string) => new Date(s + "T00:00:00").getTime();
  const vandaag = Date.now();
  const start = Math.min(...items.map((v) => t(v.startdatum)), vandaag);
  const eind = Math.max(...items.map((v) => (v.einddatum ? t(v.einddatum) : t(v.startdatum) + 3 * 365 * 864e5)), vandaag + 365 * 864e5);
  const pct = (x: number) => ((x - start) / (eind - start)) * 100;
  const jaren: number[] = [];
  for (let j = new Date(start).getFullYear() + 1; j <= new Date(eind).getFullYear(); j++) jaren.push(j);
  return (
    <div className="px-5 pb-4 pt-2">
     <div className="relative pt-5">
      {jaren.map((j) => <div key={j} className="absolute top-0 bottom-0 border-l border-line" style={{ left: `${pct(t(`${j}-01-01`))}%` }}>
        <span className="ml-1 text-[11px] text-muted">{j}</span></div>)}
      <div className="absolute top-0 bottom-0 border-l-2 border-brand-400" style={{ left: `${pct(vandaag)}%` }} title="vandaag" />
      <div className="relative space-y-1.5">
        {items.map((v) => {
          const l = pct(t(v.startdatum)), r = v.einddatum ? pct(t(v.einddatum)) : 100;
          return (
            <button key={v.id} onClick={() => onKies(v)} className="focusable relative block h-6 w-full text-left" title={`${v.naam}: ${v.startdatum} – ${v.einddatum ?? "open"}`}>
              <span className={`absolute inset-y-0 rounded ${v.actief ? "bg-brand-100" : "bg-plane"} ${!v.einddatum ? "rounded-r-none" : ""}`} style={{ left: `${l}%`, width: `${Math.max(r - l, 0.5)}%` }} />
              <span className="absolute inset-y-0 flex items-center whitespace-nowrap px-2 text-[12px] font-medium text-ink" style={{ left: `${l}%` }}>{v.naam} · € {eur0(v.termijnbedrag)}</span>
            </button>
          );
        })}
      </div>
     </div>
    </div>
  );
}

export default function Verplichtingen() {
  const qc = useQueryClient();
  const q = useQuery<V[]>({ queryKey: ["verplichtingen"], queryFn: () => api.get("/api/verplichtingen") });
  const patronen = useQuery<{ id: number; code: string }[]>({ queryKey: ["patronen"], queryFn: () => api.get("/api/patronen") });
  const reks = new Map(useRekeningen().map((r) => [r.id, `${r.nummer} ${r.omschrijving}`]));
  const [f, setF] = useState<any>(LEEG);
  const [detail, setDetail] = useState<V | null>(null);
  const stromen = useQuery<{ datum: string; bedrag: number; detail: string }[]>({ queryKey: ["vp-stromen", detail?.id],
    queryFn: () => api.get(`/api/verplichtingen/${detail!.id}/kasstromen`), enabled: !!detail });
  const n = (v: any) => (v === "" ? null : v);
  const maak = useMutation({
    mutationFn: () => api.post("/api/verplichtingen", { ...f, relatie_naam: n(f.relatie_naam), tegenrekening_iban: n(f.tegenrekening_iban),
      patroon_id: n(f.patroon_id) === null ? null : Number(f.patroon_id), einddatum: n(f.einddatum), verwacht_jaarbedrag: n(f.verwacht_jaarbedrag),
      indexatiemaand: n(f.indexatiemaand) === null ? null : Number(f.indexatiemaand) }),
    onSuccess: () => { setF(LEEG); qc.invalidateQueries({ queryKey: ["verplichtingen"] }); },
  });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/api/verplichtingen/${id}`), onSuccess: () => { setDetail(null); qc.invalidateQueries({ queryKey: ["verplichtingen"] }); } });
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  return (
    <>
      <PageTitle title="Verplichtingen" sub="Bekende contracten. Met 'vervangt begroting' maakt het contract de begroting op dezelfde rekening × eenheid op." />
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card>
            <CardHeader title="Looptijden" sub="Klik op een contract voor de kasstromen" />
            {q.data?.length ? <Tijdlijn items={q.data} onKies={setDetail} /> : <div className="p-5"><Empty>Nog geen verplichtingen.</Empty></div>}
          </Card>
          {q.data?.length ? (
            <Card>
              <table className="w-full text-[12.5px]">
                <thead className="text-left text-muted"><tr><th className="px-5 py-2 font-medium">Contract</th><th className="font-medium">Rekening</th><th className="text-right font-medium">Termijn</th><th className="pl-4 font-medium">Looptijd</th><th /></tr></thead>
                <tbody>{q.data.map((v) => (
                  <tr key={v.id} className="cursor-pointer border-t border-line hover:bg-plane" onClick={() => setDetail(v)}>
                    <td className="px-5 py-1.5">{v.naam} {!v.vervangt_begroting && <Badge>naast begroting</Badge>} {!v.actief && <Badge tone="warn">inactief</Badge>}</td>
                    <td>{reks.get(v.account_id)}</td><td className="text-right tnum">€ {eur0(v.termijnbedrag)}</td>
                    <td className="pl-4">{datumNL(v.startdatum)} – {v.einddatum ? datumNL(v.einddatum) : "open"}</td>
                    <td className="pr-5 text-right"><Button size="sm" variant="ghost" onClick={() => confirmEn(`"${v.naam}" verwijderen?`, () => del.mutate(v.id))}>✕</Button></td>
                  </tr>
                ))}</tbody>
              </table>
              <div className="px-5 pb-3"><Fout error={del.error} /></div>
            </Card>
          ) : null}
        </div>
        <Card>
          <CardHeader title="Nieuwe verplichting" />
          <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
            <Field label="Naam"><input className={inputCls} required value={f.naam} onChange={set("naam")} placeholder="Energiecontract 2027–2029" /></Field>
            <Field label="Relatie"><input className={inputCls} value={f.relatie_naam} onChange={set("relatie_naam")} /></Field>
            <Field label="IBAN relatie" hint="Voor het matchen van betalingen"><input className={inputCls} value={f.tegenrekening_iban} onChange={set("tegenrekening_iban")} /></Field>
            <Field label="Grootboekrekening"><RekeningSelect value={f.account_id} onChange={(v) => setF({ ...f, account_id: v })} /></Field>
            <Field label="Kostenplaats"><OrgSelect value={f.org_unit_id} onChange={(v) => setF({ ...f, org_unit_id: v })} leeg="Hele organisatie" /></Field>
            <Field label="Patroon" hint="Leeg = maandelijks, maandeinde">
              <select className={inputCls} value={f.patroon_id} onChange={set("patroon_id")}><option value="">Maandelijks</option>
                {patronen.data?.map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}</select></Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Termijnbedrag (€)"><input required className={inputCls} value={f.termijnbedrag} onChange={set("termijnbedrag")} /></Field>
              <Field label="Verwacht jaarbedrag" hint="voor afrekening"><input className={inputCls} value={f.verwacht_jaarbedrag} onChange={set("verwacht_jaarbedrag")} /></Field>
              <Field label="Start"><input type="date" required className={inputCls} value={f.startdatum} onChange={set("startdatum")} /></Field>
              <Field label="Einde"><input type="date" className={inputCls} value={f.einddatum} onChange={set("einddatum")} /></Field>
              <Field label="Indexatie" hint="fractie, 0.03 = 3 %"><input className={inputCls} value={f.indexatie_pct} onChange={set("indexatie_pct")} /></Field>
              <Field label="Indexatiemaand"><input type="number" min={1} max={12} className={inputCls} value={f.indexatiemaand} onChange={set("indexatiemaand")} /></Field>
            </div>
            <label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={f.vervangt_begroting} onChange={(e) => setF({ ...f, vervangt_begroting: e.target.checked })} /> Vervangt de begroting</label>
            <Fout error={maak.error} />
            <Button type="submit" disabled={!f.account_id}>Toevoegen</Button>
          </form>
        </Card>
      </div>
      <Drawer open={!!detail} onClose={() => setDetail(null)} title={detail?.naam ?? ""}>
        <table className="w-full text-[12.5px] tnum">
          <thead className="text-left text-muted"><tr><th className="py-1 font-medium">Datum</th><th className="font-medium">Soort</th><th className="text-right font-medium">Bedrag</th></tr></thead>
          <tbody>{stromen.data?.map((s, i) => <tr key={i} className="border-t border-line"><td className="py-1">{datumNL(s.datum)}</td><td>{s.detail}</td><td className="text-right">{eur0(s.bedrag)}</td></tr>)}</tbody>
        </table>
      </Drawer>
    </>
  );
}
