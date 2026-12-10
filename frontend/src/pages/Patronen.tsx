import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { eur0, Field, Fout, inputCls, inputW, OrgSelect, PageTitle, useOrgBoom } from "../components/form";
import { Badge, Button, Card, CardHeader, Drawer, Spinner } from "../components/ui";
import { confirmEn } from "./Prognoses";

interface Patroon { id: number; code: string; naam: string; soort: string; frequentie: string | null; betaalmaanden: number[] | null;
  betaaldag: number | null; vertraging_dagen: number; vertraging_maanden: number; maandprofiel: Record<string, string> | null;
  afrekenmaand: number | null; afreken_vertraging_maanden: number | null; btw_pct: number; btw_afdracht: boolean;
  basis_account_id: number | null; basis_group_id: number | null; basis_pct: number | null; systeem: boolean; actief: boolean }
interface Toewijzing { id: number; patroon_id: number; schema_id: number; account_group_id: number | null; account_id: number | null;
  org_unit_id: number | null; kostendrager_value_id: number | null; subsidie_value_id: number | null; looncomponent_code: string | null;
  vanaf_jaar: number | null; vanaf_maand: number | null; tot_jaar: number | null; tot_maand: number | null; overrides: Record<string, unknown> | null }
interface Schema { schemas: { id: number; code: string }[]; verdichtingen: { id: number; schema_id: number; code: string; naam: string; parent_id: number | null }[];
  rekeningen: { id: number; schema_id: number; nummer: string; omschrijving: string }[] }

const SOORTEN = ["GELIJK_MAAND", "VAST_TERMIJN", "VOORSCHOT_MET_AFREKENING", "WERKELIJK", "PROFIEL", "AFGELEID", "EENMALIG", "NIET_KAS"];

function samenvatting(p: Patroon): string {
  const d: string[] = [];
  if (p.frequentie) d.push(p.frequentie.toLowerCase());
  if (p.betaalmaanden?.length) d.push(`maanden ${p.betaalmaanden.join(",")}`);
  d.push(p.betaaldag ? `dag ${p.betaaldag}` : "maandeinde");
  if (p.vertraging_maanden) d.push(`+${p.vertraging_maanden} mnd`);
  if (p.vertraging_dagen) d.push(`+${p.vertraging_dagen} dagen`);
  if (p.afreken_vertraging_maanden !== null) d.push(`afrekening ${p.afreken_vertraging_maanden} mnd na boekjaar`);
  else if (p.afrekenmaand) d.push(`afrekening maand ${p.afrekenmaand}`);
  if (p.basis_pct !== null) d.push(`${(p.basis_pct * 100).toLocaleString("nl-NL")} % van basis`);
  if (p.btw_pct) d.push(`btw ${(p.btw_pct * 100).toLocaleString("nl-NL")} %${p.btw_afdracht ? " + afdracht" : ""}`);
  return p.soort === "NIET_KAS" ? "geen kasstroom" : d.join(" · ");
}

function PatroonForm({ p, onKlaar }: { p: Patroon | null; onKlaar: () => void }) {
  const [f, setF] = useState<any>(p ? { ...p, maandprofiel: p.maandprofiel ? JSON.stringify(p.maandprofiel) : "", betaalmaanden: p.betaalmaanden?.join(",") ?? "" }
    : { code: "", naam: "", soort: "GELIJK_MAAND", frequentie: "", betaalmaanden: "", betaaldag: "", vertraging_dagen: 0, vertraging_maanden: 0, maandprofiel: "",
      afrekenmaand: "", afreken_vertraging_maanden: "", btw_pct: 0, btw_afdracht: false, basis_account_id: null, basis_group_id: null, basis_pct: "", actief: true });
  const leeg = (v: any) => (v === "" || v === undefined ? null : v);
  const m = useMutation({
    mutationFn: () => {
      const body = { ...f, frequentie: leeg(f.frequentie), betaaldag: leeg(f.betaaldag), afrekenmaand: leeg(f.afrekenmaand),
        afreken_vertraging_maanden: leeg(f.afreken_vertraging_maanden), basis_pct: leeg(f.basis_pct),
        betaalmaanden: f.betaalmaanden ? String(f.betaalmaanden).split(",").map((x: string) => Number(x.trim())) : null,
        maandprofiel: f.maandprofiel ? JSON.parse(f.maandprofiel) : null };
      return p ? api.put(`/api/patronen/${p.id}`, body) : api.post("/api/patronen", body);
    },
    onSuccess: onKlaar,
  });
  const inp = (k: string, label: string, hint?: string, type = "text") => (
    <Field label={label} hint={hint}><input type={type} className={inputCls} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  );
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Code"><input className={inputCls} disabled={!!p} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase() })} /></Field>
        <Field label="Soort"><select className={inputCls} value={f.soort} onChange={(e) => setF({ ...f, soort: e.target.value })}>{SOORTEN.map((s) => <option key={s}>{s}</option>)}</select></Field>
      </div>
      {inp("naam", "Naam")}
      <div className="grid grid-cols-2 gap-3">
        <Field label="Frequentie"><select className={inputCls} value={f.frequentie ?? ""} onChange={(e) => setF({ ...f, frequentie: e.target.value })}>
          <option value="">–</option>{["MAAND", "KWARTAAL", "HALFJAAR", "JAAR"].map((s) => <option key={s}>{s}</option>)}</select></Field>
        {inp("betaalmaanden", "Betaalmaanden", "bv. 5 of 1,4,7,10")}
        {inp("betaaldag", "Betaaldag", "leeg = maandeinde", "number")}
        {inp("vertraging_dagen", "Vertraging (dagen)", undefined, "number")}
        {inp("vertraging_maanden", "Vertraging (maanden)", undefined, "number")}
        {inp("afrekenmaand", "Afrekenmaand", "VOORSCHOT", "number")}
        {inp("afreken_vertraging_maanden", "Afrekening n mnd na boekjaar", "VOORSCHOT", "number")}
        {inp("basis_pct", "Basis-%", "AFGELEID, fractie (0.30)")}
        {inp("btw_pct", "Btw-%", "fractie (0.21); onderwijs 0")}
      </div>
      {inp("maandprofiel", "Maandprofiel (JSON)", 'PROFIEL: {"1":"0.08",…,"12":"0.12"}, som = 1')}
      <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={f.btw_afdracht} onChange={(e) => setF({ ...f, btw_afdracht: e.target.checked })} /> Btw-afdracht als aparte kasstroom</label>
      <Fout error={m.error} />
      <Button type="submit">{p ? "Opslaan" : "Toevoegen"}</Button>
    </form>
  );
}

function Templates({ patronen }: { patronen: Patroon[] }) {
  const qc = useQueryClient();
  const [edit, setEdit] = useState<Patroon | null | "nieuw">(null);
  const del = useMutation({ mutationFn: (id: number) => api.del(`/api/patronen/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["patronen"] }) });
  return (
    <Card>
      <CardHeader title="Patronen" sub="Herbruikbare templates; systeempatronen zijn instelbaar maar niet verwijderbaar." right={<Button size="sm" onClick={() => setEdit("nieuw")}>+ Patroon</Button>} />
      <table className="w-full text-[13px]">
        <tbody>
          {patronen.map((p) => (
            <tr key={p.id} className="border-t border-line">
              <td className="px-5 py-2 font-mono text-[12px]">{p.code}</td>
              <td>{p.naam} {p.systeem && <Badge>systeem</Badge>}</td>
              <td><Badge tone="info">{p.soort.toLowerCase().replace(/_/g, " ")}</Badge></td>
              <td className="text-[12px] text-muted">{samenvatting(p)}</td>
              <td className="whitespace-nowrap pr-5 text-right">
                <Button size="sm" variant="ghost" onClick={() => setEdit(p)}>Wijzig</Button>
                {!p.systeem && <Button size="sm" variant="ghost" onClick={() => confirmEn(`Patroon ${p.code} verwijderen?`, () => del.mutate(p.id))}>✕</Button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="px-5 pb-3"><Fout error={del.error} /></div>
      <Drawer open={edit !== null} onClose={() => setEdit(null)} title={edit === "nieuw" ? "Nieuw patroon" : `Patroon ${edit?.code ?? ""}`}>
        {edit !== null && <PatroonForm p={edit === "nieuw" ? null : edit} onKlaar={() => { setEdit(null); qc.invalidateQueries({ queryKey: ["patronen"] }); }} />}
      </Drawer>
    </Card>
  );
}

function Toewijzingen({ patronen, schema }: { patronen: Patroon[]; schema: Schema }) {
  const qc = useQueryClient();
  const tw = useQuery<Toewijzing[]>({ queryKey: ["toewijzingen"], queryFn: () => api.get("/api/toewijzingen") });
  const boom = useOrgBoom();
  const orgNaam = useMemo(() => new Map(boom.map(({ unit }) => [unit.id, `${unit.code ?? ""} ${unit.naam}`.trim()])), [boom]);
  const pNaam = new Map(patronen.map((p) => [p.id, p.code]));
  const gNaam = new Map(schema.verdichtingen.map((g) => [g.id, `${g.code} ${g.naam}`]));
  const rNaam = new Map(schema.rekeningen.map((r) => [r.id, `${r.nummer} ${r.omschrijving}`]));
  const schemaId = schema.schemas[0]?.id;
  const [f, setF] = useState<any>({ patroon_id: patronen[0]?.id, doel: "", org_unit_id: null, looncomponent_code: "", vanaf: "", tot: "", overrides: "" });
  const maak = useMutation({
    mutationFn: () => {
      const [soort, id] = String(f.doel).split(":");
      const ym = (s: string) => (s ? s.split("-").map(Number) : [null, null]);
      const [vj, vm] = ym(f.vanaf); const [tj, tm] = ym(f.tot);
      return api.post("/api/toewijzingen", { patroon_id: Number(f.patroon_id), schema_id: schemaId,
        account_group_id: soort === "g" ? Number(id) : null, account_id: soort === "r" ? Number(id) : null,
        org_unit_id: f.org_unit_id, looncomponent_code: f.looncomponent_code || null,
        vanaf_jaar: vj, vanaf_maand: vm, tot_jaar: tj, tot_maand: tm, overrides: f.overrides ? JSON.parse(f.overrides) : null });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["toewijzingen"] }),
  });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/api/toewijzingen/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["toewijzingen"] }) });
  const per = (j: number | null, m: number | null) => (j ? `${j}-${String(m ?? 1).padStart(2, "0")}` : "");
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader title="Toewijzingen" sub="De meest specifieke toewijzing wint: rekening > verdichting (dieper wint); kostenplaats, dimensies en looncomponent maken specifieker." />
        <div className="overflow-x-auto">
          <table className="w-full text-[12.5px]">
            <thead className="text-left text-muted"><tr><th className="px-5 py-2 font-medium">#</th><th className="font-medium">Op</th><th className="font-medium">Eenheid</th>
              <th className="font-medium">Loon&shy;comp.</th><th className="font-medium">Geldig</th><th className="font-medium">Patroon</th><th /></tr></thead>
            <tbody>
              {tw.data?.map((t) => (
                <tr key={t.id} className="border-t border-line">
                  <td className="px-5 py-1.5 text-muted">{t.id}</td>
                  <td>{t.account_id ? <><Badge tone="brand">rekening</Badge> {rNaam.get(t.account_id)}</> : gNaam.get(t.account_group_id!)}</td>
                  <td className="max-w-[180px] truncate">{t.org_unit_id ? orgNaam.get(t.org_unit_id) : <span className="text-muted">hele organisatie</span>}</td>
                  <td>{t.looncomponent_code}</td>
                  <td className="whitespace-nowrap text-muted">{per(t.vanaf_jaar, t.vanaf_maand) || "…"} – {per(t.tot_jaar, t.tot_maand) || "…"}</td>
                  <td className="font-mono text-[12px]">{pNaam.get(t.patroon_id)}{t.overrides ? <span className="text-muted"> + {Object.keys(t.overrides).join(", ")}</span> : null}</td>
                  <td className="pr-5 text-right"><Button size="sm" variant="ghost" onClick={() => del.mutate(t.id)}>✕</Button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <Card>
        <CardHeader title="Nieuwe toewijzing" />
        <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
          <Field label="Patroon"><select className={inputCls} value={f.patroon_id} onChange={(e) => setF({ ...f, patroon_id: e.target.value })}>
            {patronen.map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}</select></Field>
          <Field label="Verdichting of rekening"><select className={inputCls} required value={f.doel} onChange={(e) => setF({ ...f, doel: e.target.value })}>
            <option value="">Kies…</option>
            <optgroup label="Verdichtingen">{schema.verdichtingen.map((g) => <option key={g.id} value={`g:${g.id}`}>{g.code} {g.naam}</option>)}</optgroup>
            <optgroup label="Rekeningen">{schema.rekeningen.map((r) => <option key={r.id} value={`r:${r.id}`}>{r.nummer} {r.omschrijving}</option>)}</optgroup>
          </select></Field>
          <Field label="Kostenplaats (erft naar beneden)"><OrgSelect value={f.org_unit_id} onChange={(v) => setF({ ...f, org_unit_id: v })} /></Field>
          <Field label="Looncomponent" hint="BRUTO, VAK, EJU, PENS, SOC — optioneel"><input className={inputCls} value={f.looncomponent_code} onChange={(e) => setF({ ...f, looncomponent_code: e.target.value.toUpperCase() })} /></Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Vanaf"><input type="month" className={inputCls} value={f.vanaf} onChange={(e) => setF({ ...f, vanaf: e.target.value })} /></Field>
            <Field label="T/m"><input type="month" className={inputCls} value={f.tot} onChange={(e) => setF({ ...f, tot: e.target.value })} /></Field>
          </div>
          <Field label="Overrides (JSON)" hint='bv. {"betaaldag": 20} of {"voorschot_termijnbedrag": "1000"}'><input className={inputCls} value={f.overrides} onChange={(e) => setF({ ...f, overrides: e.target.value })} /></Field>
          <Fout error={maak.error || del.error} />
          <Button type="submit" disabled={!schemaId}>Toevoegen</Button>
        </form>
      </Card>
    </div>
  );
}

interface Effectief { line_id: number; rekening: string; kostenplaats: string | null; looncomponent: string | null; jaarbedrag: number;
  patroon: string; soort: string; toewijzing_id: number | null; score: number | null; verklaring: string; melding: string | null;
  kandidaten: { toewijzing_id: number; score: number; patroon: string }[] }

function EffectiefView() {
  const versies = useQuery<{ id: number; naam: string; basisjaar: number }[]>({ queryKey: ["begrotingen"], queryFn: () => api.get("/api/begrotingen") });
  const [vid, setVid] = useState<number | null>(null);
  const [org, setOrg] = useState<number | null>(null);
  const [alleenMeldingen, setAlleen] = useState(false);
  const [lijn, setLijn] = useState<Effectief | null>(null);
  const v = versies.data?.find((x) => x.id === vid) ?? versies.data?.[0];
  const eff = useQuery<Effectief[]>({ queryKey: ["effectief", v?.id, org],
    queryFn: () => api.get(`/api/patronen/effectief?version_id=${v!.id}&jaar=${v!.basisjaar}${org ? `&org_unit_id=${org}` : ""}`), enabled: !!v });
  const vb = useQuery<{ maanden: { maand: string; begroot: number; kasstroom: number }[]; meldingen: string[] }>({
    queryKey: ["voorbeeld", lijn?.line_id], queryFn: () => api.get(`/api/patronen/voorbeeld?version_id=${v!.id}&line_id=${lijn!.line_id}`), enabled: !!lijn });
  const rijen = (eff.data ?? []).filter((e) => !alleenMeldingen || e.melding);
  return (
    <Card>
      <CardHeader title="Effectief patroon per begrotingsregel" sub={v ? `${v.naam} · januari ${v.basisjaar} · klik voor begroot vs. kasstroom` : ""}
        right={<div className="flex items-center gap-2">
          <select className={inputW("w-56")} value={v?.id ?? ""} onChange={(e) => setVid(Number(e.target.value))}>{versies.data?.map((x) => <option key={x.id} value={x.id}>{x.naam}</option>)}</select>
          <div className="w-64"><OrgSelect value={org} onChange={setOrg} /></div>
          <label className="flex items-center gap-1 whitespace-nowrap text-[12.5px]"><input type="checkbox" checked={alleenMeldingen} onChange={(e) => setAlleen(e.target.checked)} /> alleen meldingen</label>
        </div>} />
      {eff.isLoading ? <div className="px-5"><Spinner /></div> : (
        <div className="max-h-[60vh] overflow-auto">
          <table className="w-full text-[12.5px]">
            <thead className="sticky top-0 bg-surface text-left text-muted"><tr><th className="px-5 py-2 font-medium">Rekening</th><th className="font-medium">Kostenplaats</th><th className="font-medium">Comp.</th>
              <th className="text-right font-medium">Jaarbedrag</th><th className="pl-4 font-medium">Patroon</th><th className="font-medium">Waarom</th></tr></thead>
            <tbody>
              {rijen.slice(0, 500).map((e) => (
                <tr key={e.line_id} className="cursor-pointer border-t border-line hover:bg-plane" onClick={() => setLijn(e)}>
                  <td className="px-5 py-1.5">{e.rekening}</td><td className="max-w-[220px] truncate pr-3">{e.kostenplaats}</td><td className="pr-3">{e.looncomponent}</td>
                  <td className="text-right tnum">{eur0(e.jaarbedrag)}</td>
                  <td className="whitespace-nowrap pl-4 pr-4 font-mono text-[12px]">{e.patroon}</td>
                  <td className="pr-5 text-[12px] text-ink-soft">{e.melding ? <Badge tone={e.melding === "GEEN_PATROON" ? "warn" : "bad"}>⚠ {e.melding.toLowerCase().replace(/_/g, " ")}</Badge> : e.verklaring}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rijen.length > 500 && <p className="px-5 py-2 text-[12px] text-muted">Eerste 500 van {rijen.length}; filter op kostenplaats.</p>}
        </div>
      )}
      <Drawer open={!!lijn} onClose={() => setLijn(null)} title={lijn ? `${lijn.rekening} · ${lijn.kostenplaats ?? ""}` : ""} width="max-w-xl">
        {lijn && (
          <div className="space-y-4 text-[13px]">
            <p>{lijn.verklaring}</p>
            {lijn.kandidaten.length > 0 && (
              <table className="w-full"><thead className="text-left text-muted"><tr><th className="font-medium">Toewijzing</th><th className="font-medium">Patroon</th><th className="text-right font-medium">Score</th></tr></thead>
                <tbody>{lijn.kandidaten.map((k, i) => <tr key={k.toewijzing_id} className={`border-t border-line ${i === 0 && !lijn.melding ? "font-semibold" : ""}`}><td className="py-1">#{k.toewijzing_id}</td><td>{k.patroon}</td><td className="text-right tnum">{k.score}</td></tr>)}</tbody></table>
            )}
            {vb.data && (
              <table className="w-full tnum"><thead className="text-left text-muted"><tr><th className="font-medium">Maand</th><th className="text-right font-medium">Begroot</th><th className="text-right font-medium">Kasstroom</th></tr></thead>
                <tbody>{vb.data.maanden.map((m) => <tr key={m.maand} className="border-t border-line"><td className="py-1">{m.maand}</td><td className="text-right">{eur0(m.begroot)}</td><td className="text-right font-medium">{eur0(m.kasstroom)}</td></tr>)}</tbody></table>
            )}
            {vb.data?.meldingen.map((m, i) => <p key={i} className="text-bad">{m}</p>)}
          </div>
        )}
      </Drawer>
    </Card>
  );
}

export default function Patronen() {
  const [tab, setTab] = useState<"effectief" | "toewijzingen" | "templates">("effectief");
  const patronen = useQuery<Patroon[]>({ queryKey: ["patronen"], queryFn: () => api.get("/api/patronen") });
  const schema = useQuery<Schema>({ queryKey: ["rekeningschema"], queryFn: () => api.get("/api/rekeningschema") });
  return (
    <>
      <PageTitle title="Kasstroompatronen" sub="Hoe begrote bedragen kasstromen worden — per grootboekrekening én per kostenplaats." />
      <div className="mb-4 flex gap-1">
        {([["effectief", "Effectief per regel"], ["toewijzingen", "Toewijzingen"], ["templates", "Patronen"]] as const).map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`focusable rounded-lg px-3 py-1.5 text-[13px] ${tab === k ? "bg-surface font-medium text-ink shadow-sm" : "text-ink-soft hover:bg-surface/60"}`}>{l}</button>
        ))}
      </div>
      {!patronen.data || !schema.data ? <Spinner /> : tab === "templates" ? <Templates patronen={patronen.data} />
        : tab === "toewijzingen" ? <Toewijzingen patronen={patronen.data} schema={schema.data} /> : <EffectiefView />}
    </>
  );
}
