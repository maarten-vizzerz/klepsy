import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { datumNL, eur0, Field, Fout, inputCls, inputW, OrgSelect, PageTitle, RekeningSelect, useOrgBoom, useRekeningen } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty } from "../components/ui";
import { usePrognose } from "../prognose";
import { confirmEn } from "./Prognoses";

interface Mut { id: number; soort: string; account_group_id: number | null; account_id: number | null; org_unit_id: number | null;
  vanaf_jaar: number | null; vanaf_maand: number | null; tot_jaar: number | null; tot_maand: number | null;
  percentage: number | null; bedrag: number | null; patroon_id: number | null }
interface Scen { id: number; naam: string; omschrijving: string | null; mutaties: Mut[] }
interface Corr { id: number; scenario_id: number | null; datum: string; bedrag: number; omschrijving: string; toelichting: string }

const per = (j: number | null, m: number | null) => (j ? `${j}-${String(m ?? 1).padStart(2, "0")}` : "…");

function MutatieForm({ s, onKlaar }: { s: Scen; onKlaar: () => void }) {
  const schema = useQuery<{ verdichtingen: { id: number; code: string; naam: string }[] }>({ queryKey: ["rekeningschema"], queryFn: () => api.get("/api/rekeningschema") });
  const patronen = useQuery<{ id: number; code: string }[]>({ queryKey: ["patronen"], queryFn: () => api.get("/api/patronen") });
  const [f, setF] = useState<any>({ soort: "PERCENTAGE", doel: "", org_unit_id: null, vanaf: "", tot: "", percentage: "", bedrag: "", patroon_id: "" });
  const m = useMutation({
    mutationFn: () => {
      const [k, id] = String(f.doel).split(":");
      const ym = (s_: string) => (s_ ? s_.split("-").map(Number) : [null, null]);
      const [vj, vm] = ym(f.vanaf); const [tj, tm] = ym(f.tot);
      return api.post(`/api/scenarios/${s.id}/mutaties`, { soort: f.soort, account_group_id: k === "g" ? Number(id) : null,
        account_id: k === "r" ? Number(id) : null, org_unit_id: f.org_unit_id, vanaf_jaar: vj, vanaf_maand: vm, tot_jaar: tj, tot_maand: tm,
        percentage: f.soort === "PERCENTAGE" ? String(Number(f.percentage) / 100) : null,
        bedrag: f.soort === "BEDRAG" ? f.bedrag : null, patroon_id: f.soort === "PATROONWISSEL" ? Number(f.patroon_id) : null });
    },
    onSuccess: onKlaar,
  });
  const reks = useRekeningen();
  return (
    <form className="grid gap-2 border-t border-line p-5 sm:grid-cols-2 lg:grid-cols-4" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
      <Field label="Soort"><select className={inputCls} value={f.soort} onChange={(e) => setF({ ...f, soort: e.target.value })}>
        <option value="PERCENTAGE">Percentage</option><option value="BEDRAG">Vast bedrag per maand</option><option value="PATROONWISSEL">Patroonwissel</option></select></Field>
      <Field label={f.soort === "BEDRAG" ? "Rekening" : "Verdichting of rekening"}>
        <select className={inputCls} required value={f.doel} onChange={(e) => setF({ ...f, doel: e.target.value })}>
          <option value="">Kies…</option>
          {f.soort !== "BEDRAG" && <optgroup label="Verdichtingen">{schema.data?.verdichtingen.map((g) => <option key={g.id} value={`g:${g.id}`}>{g.code} {g.naam}</option>)}</optgroup>}
          <optgroup label="Rekeningen">{reks.map((r) => <option key={r.id} value={`r:${r.id}`}>{r.nummer} {r.omschrijving}</option>)}</optgroup>
        </select></Field>
      <Field label="Eenheid (en alles eronder)"><OrgSelect value={f.org_unit_id} onChange={(v) => setF({ ...f, org_unit_id: v })} /></Field>
      {f.soort === "PERCENTAGE" && <Field label="Percentage" hint="bv. -3 voor −3 %"><input required className={inputCls} value={f.percentage} onChange={(e) => setF({ ...f, percentage: e.target.value.replace(",", ".") })} /></Field>}
      {f.soort === "BEDRAG" && <Field label="Bedrag per maand" hint="lasten negatief, baten positief"><input required className={inputCls} value={f.bedrag} onChange={(e) => setF({ ...f, bedrag: e.target.value.replace(",", ".") })} /></Field>}
      {f.soort === "PATROONWISSEL" && <Field label="Nieuw patroon"><select required className={inputCls} value={f.patroon_id} onChange={(e) => setF({ ...f, patroon_id: e.target.value })}>
        <option value="">Kies…</option>{patronen.data?.map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}</select></Field>}
      <Field label="Vanaf"><input type="month" className={inputCls} value={f.vanaf} onChange={(e) => setF({ ...f, vanaf: e.target.value })} /></Field>
      <Field label="T/m"><input type="month" className={inputCls} value={f.tot} onChange={(e) => setF({ ...f, tot: e.target.value })} /></Field>
      <div className="flex items-end gap-2"><Button type="submit" size="sm">Mutatie toevoegen</Button></div>
      <div className="sm:col-span-2 lg:col-span-4"><Fout error={m.error} /></div>
    </form>
  );
}

function ScenarioKaart({ s }: { s: Scen }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const { huidig, kies } = usePrognose();
  const boom = useOrgBoom();
  const org = new Map(boom.map(({ unit }) => [unit.id, `${unit.code ?? ""} ${unit.naam}`.trim()]));
  const schema = useQuery<{ verdichtingen: { id: number; code: string; naam: string }[] }>({ queryKey: ["rekeningschema"], queryFn: () => api.get("/api/rekeningschema") });
  const groep = new Map(schema.data?.verdichtingen.map((g) => [g.id, `${g.code} ${g.naam}`]));
  const reks = new Map(useRekeningen().map((r) => [r.id, `${r.nummer} ${r.omschrijving}`]));
  const vernieuw = () => qc.invalidateQueries({ queryKey: ["scenarios"] });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/api/scenario-mutaties/${id}`), onSuccess: vernieuw });
  const delS = useMutation({ mutationFn: () => api.del(`/api/scenarios/${s.id}`), onSuccess: vernieuw });
  const bereken = useMutation({
    mutationFn: () => api.post("/api/prognoses", { naam: `${huidig!.naam} — scenario ${s.naam}`, budget_version_id: huidig!.budget_version_id,
      peildatum: huidig!.peildatum, horizon_maanden: huidig!.horizon_maanden, weken_detail: huidig!.weken_detail,
      inhaal: huidig!.inhaal, vervallen_open_post_dagen: huidig!.vervallen_open_post_dagen, scenario_id: s.id }),
    onSuccess: (p: any) => { qc.invalidateQueries(); nav(`/vergelijken?a=${huidig!.id}&b=${p.id}`); kies(huidig!.id); },
  });
  return (
    <Card>
      <CardHeader title={s.naam} sub={s.omschrijving ?? undefined} right={<div className="flex gap-1.5">
        <Button size="sm" disabled={!huidig || bereken.isPending} onClick={() => bereken.mutate()}>{bereken.isPending ? "Berekenen…" : "Bereken naast basis"}</Button>
        <Button size="sm" variant="ghost" onClick={() => confirmEn(`Scenario "${s.naam}" verwijderen?`, () => delS.mutate())}>✕</Button></div>} />
      {huidig && <p className="px-5 pt-3 text-[12px] text-muted">Basis: {huidig.naam} (peildatum {datumNL(huidig.peildatum)})</p>}
      <div className="px-5 py-3"><Fout error={bereken.error || delS.error} /></div>
      {s.mutaties.length ? (
        <table className="w-full text-[12.5px]">
          <tbody>{s.mutaties.map((m) => (
            <tr key={m.id} className="border-t border-line">
              <td className="px-5 py-1.5"><Badge tone="info">{m.soort.toLowerCase()}</Badge></td>
              <td>{m.account_id ? reks.get(m.account_id) : groep.get(m.account_group_id!)}</td>
              <td className="text-ink-soft">{m.org_unit_id ? org.get(m.org_unit_id) : "hele organisatie"}</td>
              <td className="whitespace-nowrap text-muted">{per(m.vanaf_jaar, m.vanaf_maand)} – {per(m.tot_jaar, m.tot_maand)}</td>
              <td className="text-right tnum font-medium">{m.percentage !== null ? `${(m.percentage * 100).toLocaleString("nl-NL")} %` : m.bedrag !== null ? `€ ${eur0(m.bedrag)}/mnd` : `patroon #${m.patroon_id}`}</td>
              <td className="pr-5 text-right"><Button size="sm" variant="ghost" onClick={() => del.mutate(m.id)}>✕</Button></td>
            </tr>))}</tbody>
        </table>
      ) : <p className="px-5 pb-3 text-[13px] text-muted">Nog geen mutaties.</p>}
      <MutatieForm s={s} onKlaar={vernieuw} />
    </Card>
  );
}

function Correcties({ scenarios }: { scenarios: Scen[] }) {
  const qc = useQueryClient();
  const q = useQuery<Corr[]>({ queryKey: ["correcties"], queryFn: () => api.get("/api/correcties") });
  const [f, setF] = useState<any>({ scenario_id: "", datum: "", bedrag: "", omschrijving: "", toelichting: "", account_id: null });
  const maak = useMutation({ mutationFn: () => api.post("/api/correcties", { ...f, scenario_id: f.scenario_id ? Number(f.scenario_id) : null }),
    onSuccess: () => { setF({ ...f, datum: "", bedrag: "", omschrijving: "", toelichting: "" }); qc.invalidateQueries({ queryKey: ["correcties"] }); } });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/api/correcties/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["correcties"] }) });
  const sn = new Map(scenarios.map((s) => [s.id, s.naam]));
  return (
    <Card>
      <CardHeader title="Handmatige correcties" sub="Losse kasstroom op datum met verplichte toelichting. Zonder scenario telt hij in elke prognose (na herberekenen)." />
      {q.data?.length ? (
        <table className="w-full text-[12.5px]"><tbody>{q.data.map((c) => (
          <tr key={c.id} className="border-t border-line"><td className="px-5 py-1.5 whitespace-nowrap">{datumNL(c.datum)}</td><td>{c.omschrijving}</td>
            <td className="text-muted">{c.toelichting}</td><td>{c.scenario_id ? <Badge tone="info">{sn.get(c.scenario_id)}</Badge> : <Badge>basis</Badge>}</td>
            <td className="text-right tnum">€ {eur0(c.bedrag)}</td><td className="pr-5 text-right"><Button size="sm" variant="ghost" onClick={() => del.mutate(c.id)}>✕</Button></td></tr>
        ))}</tbody></table>
      ) : null}
      <form className="grid gap-2 border-t border-line p-5 sm:grid-cols-3" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
        <Field label="Datum"><input type="date" required className={inputCls} value={f.datum} onChange={(e) => setF({ ...f, datum: e.target.value })} /></Field>
        <Field label="Bedrag" hint="+ ontvangst, − uitgave"><input required className={inputCls} value={f.bedrag} onChange={(e) => setF({ ...f, bedrag: e.target.value.replace(",", ".") })} /></Field>
        <Field label="Scenario"><select className={inputCls} value={f.scenario_id} onChange={(e) => setF({ ...f, scenario_id: e.target.value })}>
          <option value="">Basis (alle prognoses)</option>{scenarios.map((s) => <option key={s.id} value={s.id}>{s.naam}</option>)}</select></Field>
        <Field label="Omschrijving"><input required className={inputCls} value={f.omschrijving} onChange={(e) => setF({ ...f, omschrijving: e.target.value })} /></Field>
        <Field label="Toelichting (verplicht)"><input required minLength={3} className={inputCls} value={f.toelichting} onChange={(e) => setF({ ...f, toelichting: e.target.value })} /></Field>
        <Field label="Rekening (optioneel)"><RekeningSelect value={f.account_id} onChange={(v) => setF({ ...f, account_id: v })} leeg="Geen" /></Field>
        <div className="sm:col-span-3 flex items-center gap-3"><Button type="submit" size="sm">Correctie toevoegen</Button><Fout error={maak.error} /></div>
      </form>
    </Card>
  );
}

export default function Scenarios() {
  const qc = useQueryClient();
  const q = useQuery<Scen[]>({ queryKey: ["scenarios"], queryFn: () => api.get("/api/scenarios") });
  const [naam, setNaam] = useState("");
  const maak = useMutation({ mutationFn: () => api.post("/api/scenarios", { naam }), onSuccess: () => { setNaam(""); qc.invalidateQueries({ queryKey: ["scenarios"] }); } });
  return (
    <>
      <PageTitle title="Scenario's" sub="Mutaties op de basis: % of vast bedrag op verdichting/rekening × eenheid × periode, of een ander patroon. Patronen en afgeleide stromen rekenen mee."
        right={<form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
          <input className={inputW("w-56")} required placeholder="Nieuw scenario, bv. Leerlingendaling" value={naam} onChange={(e) => setNaam(e.target.value)} />
          <Button type="submit">Toevoegen</Button></form>} />
      <div className="space-y-5">
        {q.data?.length === 0 && <Empty>Nog geen scenario's.</Empty>}
        {q.data?.map((s) => <ScenarioKaart key={s.id} s={s} />)}
        <Correcties scenarios={q.data ?? []} />
      </div>
    </>
  );
}
