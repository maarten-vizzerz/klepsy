import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { datumNL, eur0, Field, Fout, inputCls, inputW, PageTitle } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty } from "../components/ui";

interface Stroom { connector: string; velden: Record<string, string | null>; soort?: string; teken_omkeren?: boolean }
interface Instellingen {
  vanaf: string | null; grootboek: Stroom; open_posten: Stroom[]; bankdagboeken: Record<string, string>;
  doorgeefrekeningen: string[]; beginbalans_overnemen: boolean;
}
interface Koppeling {
  id: number; naam: string; omgeving_id: string; omgevingstype: string; token_ingesteld: boolean; actief: boolean;
  instellingen: Instellingen; laatste_sync_op: string | null; laatste_sync_status: any;
}
interface VeldSpec { veld: string; verplicht: boolean; omschrijving: string }
interface Standaard { instellingen: Instellingen; velden: { grootboek: VeldSpec[]; open_posten: VeldSpec[] } }
interface Toets { verbonden: boolean; fout?: string; getconnectors?: string[];
  stromen?: { stroom: string; connector: string; aanwezig: boolean; problemen: string[]; voorstel?: Record<string, string> }[] }

const TYPES = [["PRODUCTIE", "Productie (rest)"], ["TEST", "Test (resttest)"], ["ACCEPT", "Accept (restaccept)"]];

export default function Koppelingen() {
  const qc = useQueryClient();
  const lijst = useQuery<Koppeling[]>({ queryKey: ["koppelingen"], queryFn: () => api.get("/api/koppelingen") });
  const std = useQuery<Standaard>({ queryKey: ["koppelingen-standaard"], queryFn: () => api.get("/api/koppelingen/standaard") });
  const [nieuw, setNieuw] = useState({ naam: "AFAS Profit", omgeving_id: "", omgevingstype: "PRODUCTIE", token: "" });
  const maak = useMutation({
    mutationFn: () => api.post("/api/koppelingen", nieuw),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["koppelingen"] }); setNieuw({ ...nieuw, omgeving_id: "", token: "" }); },
  });

  return (
    <>
      <PageTitle title="Koppelingen" sub="Grootboek, bank (via de bankdagboeken) en open posten rechtstreeks uit AFAS Profit." />
      <div className="grid gap-5 xl:grid-cols-3">
        <div className="space-y-5 xl:col-span-2">
          {lijst.data?.length === 0 && <Empty>Nog geen koppeling. Maak er rechts een aan.</Empty>}
          {std.data && lijst.data?.map((k) => <KoppelingKaart key={k.id} k={k} std={std.data!} />)}
        </div>
        <div className="space-y-5">
          <Card>
            <CardHeader title="Nieuwe AFAS-koppeling" />
            <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
              <Field label="Naam"><input className={inputCls} required value={nieuw.naam} onChange={(e) => setNieuw({ ...nieuw, naam: e.target.value })} /></Field>
              <Field label="Omgevingsnummer" hint="Het nummer in de AFAS-URL, bv. 12345">
                <input className={inputCls} required inputMode="numeric" pattern="\d{4,8}" value={nieuw.omgeving_id} onChange={(e) => setNieuw({ ...nieuw, omgeving_id: e.target.value.trim() })} />
              </Field>
              <Field label="Omgevingstype">
                <select className={inputCls} value={nieuw.omgevingstype} onChange={(e) => setNieuw({ ...nieuw, omgevingstype: e.target.value })}>
                  {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </Field>
              <Field label="Token" hint="Wordt versleuteld opgeslagen en is daarna niet meer zichtbaar">
                <input type="password" autoComplete="off" className={inputCls} value={nieuw.token} onChange={(e) => setNieuw({ ...nieuw, token: e.target.value })} />
              </Field>
              <Fout error={maak.error} />
              <Button type="submit">Aanmaken</Button>
            </form>
          </Card>
          <Card>
            <CardHeader title="Hoe het werkt" />
            <ul className="list-disc space-y-1.5 p-5 pl-9 text-[13px] text-muted">
              <li>Grootboekmutaties vanaf de ingestelde datum vervangen bij elke synchronisatie de vorige AFAS-ophaal.</li>
              <li>Regels in een <b>bankdagboek</b> worden bankmutaties, meteen ingedeeld op de tegenrekening en kostenplaats.</li>
              <li>Staat de tegenboeking op een <b>doorgeefrekening</b> (te rubriceren, kruisposten, debiteuren, crediteuren), dan zoekt Klepsy de open post of regel erbij.</li>
              <li>Handmatige classificaties in Klepsy blijven altijd staan.</li>
              <li>Banksaldo = beginbalans (periode 0) + mutaties van dat jaar.</li>
            </ul>
          </Card>
        </div>
      </div>
    </>
  );
}

function KoppelingKaart({ k, std }: { k: Koppeling; std: Standaard }) {
  const qc = useQueryClient();
  const [f, setF] = useState(() => ({ ...k, token: "", token_wissen: false }));
  useEffect(() => setF({ ...k, token: "", token_wissen: false }), [k]);
  const [toets, setToets] = useState<Toets | null>(null);
  const banken = useQuery<{ id: number; iban: string; naam: string }[]>({ queryKey: ["bank"], queryFn: () => api.get("/api/bank/rekeningen") });
  const inst = f.instellingen;
  const zetInst = (i: Partial<Instellingen>) => setF({ ...f, instellingen: { ...inst, ...i } });

  const bewaar = useMutation({
    mutationFn: () => api.put(`/api/koppelingen/${k.id}`, { naam: f.naam, omgeving_id: f.omgeving_id, omgevingstype: f.omgevingstype,
      token: f.token || null, token_wissen: f.token_wissen, actief: f.actief, instellingen: inst }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["koppelingen"] }),
  });
  const test = useMutation({ mutationFn: async () => { await bewaar.mutateAsync(); return api.post(`/api/koppelingen/${k.id}/toets`); },
    onSuccess: (r: Toets) => setToets(r) });
  const sync = useMutation({ mutationFn: async () => { await bewaar.mutateAsync(); return api.post(`/api/koppelingen/${k.id}/synchroniseer`); },
    onSuccess: () => qc.invalidateQueries() });
  const verwijder = useMutation({ mutationFn: () => api.del(`/api/koppelingen/${k.id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["koppelingen"] }) });

  const neemVoorstel = (stroom: string, voorstel: Record<string, string>) => {
    if (stroom === "grootboek") zetInst({ grootboek: { ...inst.grootboek, velden: { ...inst.grootboek.velden, ...voorstel } } });
    else zetInst({ open_posten: inst.open_posten.map((o) => `open_posten:${o.soort}` === stroom ? { ...o, velden: { ...o.velden, ...voorstel } } : o) });
  };
  const dagboeken = Object.entries(inst.bankdagboeken ?? {});
  const s = k.laatste_sync_status;

  return (
    <Card>
      <CardHeader title={k.naam} sub={`AFAS-omgeving ${k.omgeving_id} · ${k.omgevingstype.toLowerCase()}`}
        right={<div className="flex gap-1">
          {k.token_ingesteld ? <Badge tone="good">token ingesteld</Badge> : <Badge tone="warn">geen token</Badge>}
          {!k.actief && <Badge>inactief</Badge>}
        </div>} />
      <div className="space-y-6 p-5 text-[13px]">
        {/* status laatste synchronisatie */}
        {s && (
          <div className={`rounded-lg border p-3 ${s.ok ? "border-line" : "border-bad/40 bg-bad/5"}`}>
            <p className="font-medium">Laatste synchronisatie {k.laatste_sync_op && `· ${new Date(k.laatste_sync_op).toLocaleString("nl-NL")}`}
              {" "}{s.ok ? <Badge tone="good">gelukt</Badge> : <Badge tone="bad">mislukt</Badge>}</p>
            {!s.ok && <p className="mt-1 text-bad">{s.fout}</p>}
            {s.ok && (
              <div className="mt-2 grid gap-x-6 gap-y-1 text-muted sm:grid-cols-2">
                <span>Grootboekregels: <b className="text-ink">{s.grootboek?.weggeschreven}</b> (fouten {s.grootboek?.fouten})</span>
                <span>Bank: <b className="text-ink">{s.bank?.nieuw}</b> nieuw, {s.bank?.bijgewerkt} bijgewerkt, {s.bank?.verwijderd} verwijderd</span>
                {Object.entries(s.bank?.saldi ?? {}).map(([iban, v]: [string, any]) =>
                  <span key={iban}>Saldo {iban.slice(-4)}: <b className="text-ink">€ {eur0(Number(v.saldo))}</b> op {datumNL(v.datum)}</span>)}
                {(s.open_posten ?? []).map((o: any) => <span key={o.connector}>Open posten {o.soort.toLowerCase()}: <b className="text-ink">{o.posten}</b> (fouten {o.fouten})</span>)}
                <span>Matching: {s.matching?.geclassificeerd ?? 0} ingedeeld, {s.matching?.onbekend ?? 0} naar de werklijst</span>
              </div>
            )}
            {(s.meldingen ?? []).length > 0 && <ul className="mt-2 list-disc pl-5 text-amber-700">{s.meldingen.map((m: string) => <li key={m}>{m}</li>)}</ul>}
            {[...(s.grootboek?.voorbeeldfouten ?? []), ...(s.open_posten ?? []).flatMap((o: any) => o.voorbeeldfouten ?? [])].slice(0, 8).map((x: any, i: number) =>
              <p key={i} className="text-[12px] text-muted">regel {x.regel}: {x.tekst}</p>)}
          </div>
        )}

        <section className="grid gap-3 sm:grid-cols-2">
          <Field label="Naam"><input className={inputCls} value={f.naam} onChange={(e) => setF({ ...f, naam: e.target.value })} /></Field>
          <Field label="Omgevingsnummer"><input className={inputCls} value={f.omgeving_id} onChange={(e) => setF({ ...f, omgeving_id: e.target.value.trim() })} /></Field>
          <Field label="Omgevingstype">
            <select className={inputCls} value={f.omgevingstype} onChange={(e) => setF({ ...f, omgevingstype: e.target.value })}>
              {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </Field>
          <Field label="Nieuw token" hint={k.token_ingesteld ? "Leeg laten om het huidige token te houden" : "Nog geen token"}>
            <input type="password" autoComplete="off" className={inputCls} value={f.token} onChange={(e) => setF({ ...f, token: e.target.value, token_wissen: false })} />
          </Field>
          <Field label="Ophalen vanaf (boekdatum)" hint="Leeg = 1 januari van dit jaar. Moet 1 januari zijn om het banksaldo af te leiden.">
            <input type="date" className={inputCls} value={inst.vanaf ?? ""} onChange={(e) => zetInst({ vanaf: e.target.value || null })} />
          </Field>
          <div className="space-y-2 pt-6">
            <label className="flex items-center gap-2"><input type="checkbox" checked={inst.beginbalans_overnemen} onChange={(e) => zetInst({ beginbalans_overnemen: e.target.checked })} /> Beginbalans (periode 0) overnemen voor de kengetallen</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={f.actief} onChange={(e) => setF({ ...f, actief: e.target.checked })} /> Actief (ook voor de geplande synchronisatie)</label>
            {k.token_ingesteld && <label className="flex items-center gap-2"><input type="checkbox" checked={f.token_wissen} onChange={(e) => setF({ ...f, token_wissen: e.target.checked, token: "" })} /> Token verwijderen</label>}
          </div>
        </section>

        <section>
          <h3 className="mb-2 font-medium">Bankdagboeken</h3>
          <p className="mb-2 text-muted">Per AFAS-dagboek de bankrekening in Klepsy. Alleen deze dagboeken leveren bankmutaties.</p>
          <div className="space-y-2">
            {dagboeken.map(([code, iban], i) => (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <input className={inputW("w-28")} placeholder="Dagboek" value={code} onChange={(e) => {
                  const n = [...dagboeken]; n[i] = [e.target.value.trim(), iban]; zetInst({ bankdagboeken: Object.fromEntries(n) });
                }} />
                <span className="text-muted">→</span>
                <select className={inputW("w-72")} value={iban} onChange={(e) => {
                  const n = [...dagboeken]; n[i] = [code, e.target.value]; zetInst({ bankdagboeken: Object.fromEntries(n) });
                }}>
                  <option value="">Kies bankrekening…</option>
                  {banken.data?.map((b) => <option key={b.id} value={b.iban}>{b.naam} · {b.iban}</option>)}
                </select>
                <Button size="sm" variant="ghost" onClick={() => zetInst({ bankdagboeken: Object.fromEntries(dagboeken.filter((_, j) => j !== i)) })}>Verwijderen</Button>
              </div>
            ))}
            <Button size="sm" variant="outline" onClick={() => zetInst({ bankdagboeken: { ...inst.bankdagboeken, "": "" } })} disabled={"" in (inst.bankdagboeken ?? {})}>Dagboek toevoegen</Button>
          </div>
        </section>

        <Field label="Doorgeefrekeningen" hint="Rekeningnummers, komma-gescheiden: te rubriceren, kruisposten, debiteuren, crediteuren. Bankregels hierop worden via open posten en regels ingedeeld.">
          <input className={inputCls} value={(inst.doorgeefrekeningen ?? []).join(", ")}
            onChange={(e) => zetInst({ doorgeefrekeningen: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} />
        </Field>

        <section className="space-y-4">
          <h3 className="font-medium">GetConnectors en velden</h3>
          <VeldTabel titel="Grootboekmutaties" stroom={inst.grootboek} spec={std.velden.grootboek}
            onChange={(g) => zetInst({ grootboek: g })} />
          {inst.open_posten.map((o, i) => (
            <VeldTabel key={i} titel={`Open posten ${o.soort === "DEBITEUR" ? "debiteuren" : "crediteuren"}`} stroom={o} spec={std.velden.open_posten}
              onChange={(n) => zetInst({ open_posten: inst.open_posten.map((x, j) => j === i ? n : x) })} tekenOmkeren />
          ))}
        </section>

        {toets && (
          <div className={`rounded-lg border p-3 ${toets.verbonden ? "border-line" : "border-bad/40 bg-bad/5"}`}>
            {!toets.verbonden ? <p className="text-bad">{toets.fout}</p> : <>
              <p className="font-medium">Verbonden. Beschikbare GetConnectors: <span className="font-normal text-muted">{toets.getconnectors?.join(", ") || "geen"}</span></p>
              {toets.stromen?.map((st) => (
                <div key={st.stroom} className="mt-2">
                  <p>{st.connector}: {st.problemen.length === 0 ? <Badge tone="good">in orde</Badge> : <Badge tone="warn">{st.problemen.length} punt(en)</Badge>}</p>
                  <ul className="list-disc pl-5 text-muted">{st.problemen.map((p) => <li key={p}>{p}</li>)}</ul>
                  {st.voorstel && Object.keys(st.voorstel).length > 0 && st.problemen.length > 0 &&
                    <Button size="sm" variant="outline" onClick={() => neemVoorstel(st.stroom, st.voorstel!)}>Voorstel uit AFAS-velden overnemen</Button>}
                </div>
              ))}
            </>}
          </div>
        )}

        <Fout error={bewaar.error ?? test.error ?? sync.error ?? verwijder.error} />
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => bewaar.mutate()} disabled={bewaar.isPending}>Opslaan</Button>
          <Button variant="outline" onClick={() => test.mutate()} disabled={test.isPending}>{test.isPending ? "Testen…" : "Verbinding testen"}</Button>
          <Button variant="outline" onClick={() => sync.mutate()} disabled={sync.isPending || !k.token_ingesteld}>{sync.isPending ? "Synchroniseren…" : "Nu synchroniseren"}</Button>
          <span className="flex-1" />
          <Button variant="ghost" onClick={() => { if (confirm("Koppeling en token verwijderen? Opgehaalde gegevens blijven staan.")) verwijder.mutate(); }}>Verwijderen</Button>
        </div>
      </div>
    </Card>
  );
}

function VeldTabel({ titel, stroom, spec, onChange, tekenOmkeren }: {
  titel: string; stroom: Stroom; spec: VeldSpec[]; onChange: (s: Stroom) => void; tekenOmkeren?: boolean;
}) {
  return (
    <details className="rounded-lg border border-line">
      <summary className="flex cursor-pointer flex-wrap items-center gap-3 px-3 py-2">
        <span className="font-medium">{titel}</span>
        <span className="text-muted">GetConnector</span>
        <input className={inputW("w-64")} value={stroom.connector} onClick={(e) => e.stopPropagation()} onChange={(e) => onChange({ ...stroom, connector: e.target.value.trim() })} />
        {tekenOmkeren && <label className="flex items-center gap-1.5 text-muted" onClick={(e) => e.stopPropagation()}>
          <input type="checkbox" checked={!!stroom.teken_omkeren} onChange={(e) => onChange({ ...stroom, teken_omkeren: e.target.checked })} /> teken omkeren</label>}
      </summary>
      <table className="w-full border-t border-line text-[12.5px]">
        <thead><tr className="text-left text-muted"><th className="px-3 py-1.5 font-normal">Klepsy-veld</th><th className="px-3 py-1.5 font-normal">AFAS-veld-id</th></tr></thead>
        <tbody>
          {spec.map((v) => (
            <tr key={v.veld} className="border-t border-line/60">
              <td className="px-3 py-1">{v.omschrijving}{v.verplicht && <span className="text-bad"> *</span>}</td>
              <td className="px-3 py-1"><input className={inputW("w-56")} value={stroom.velden?.[v.veld] ?? ""}
                onChange={(e) => onChange({ ...stroom, velden: { ...stroom.velden, [v.veld]: e.target.value.trim() || null } })} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
