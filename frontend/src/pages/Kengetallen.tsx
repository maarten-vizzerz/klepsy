import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { MultiLineChart, REEKS_KLEUREN } from "../components/charts";
import { eur0, Field, Fout, inputCls, PageTitle, periodeLabel } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty, Spinner, StatTile } from "../components/ui";
import { usePrognose } from "../prognose";
import { PrognoseKiezer } from "./Liquiditeit";

export interface KG { balans: Record<string, number> | null; melding?: string; totale_baten: number; current_ratio: number | null;
  current_ratio_reeks: { periode: string; waarde: number | null }[]; laagste_current_ratio: { periode: string; waarde: number } | null;
  solvabiliteit2: number | null; normatief_ev: number; publiek_ev: number; bovenmatig: number;
  signalen: { code: string; tekst: string }[]; parameters: Record<string, number> }

const nl2 = (n: number | null | undefined) => (n === null || n === undefined ? "–" : n.toLocaleString("nl-NL", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

export function KengetalTegels({ k }: { k: KG }) {
  const p = k.parameters;
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      <StatTile label="Liquiditeit (current ratio)" value={nl2(k.current_ratio)} sub={`signaal < ${nl2(p.liquiditeit_signaal)}`}
        tone={k.current_ratio !== null && k.current_ratio < p.liquiditeit_signaal ? "bad" : "neutral"} />
      <StatTile label="Laagste geprojecteerd" value={nl2(k.laagste_current_ratio?.waarde)} sub={k.laagste_current_ratio ? periodeLabel(k.laagste_current_ratio.periode) : undefined}
        tone={k.laagste_current_ratio && k.laagste_current_ratio.waarde < p.liquiditeit_signaal ? "bad" : "neutral"}
        delta={k.laagste_current_ratio && k.laagste_current_ratio.waarde < p.liquiditeit_signaal ? "onder signaal ·" : undefined} />
      <StatTile label="Solvabiliteit 2" value={nl2(k.solvabiliteit2)} sub={`signaal < ${nl2(p.solvabiliteit2_signaal)}`}
        tone={k.solvabiliteit2 !== null && k.solvabiliteit2 < p.solvabiliteit2_signaal ? "bad" : "neutral"} />
      <StatTile label="Publiek EV t.o.v. normatief" value={`€ ${eur0(k.bovenmatig)}`}
        sub={`normatief € ${eur0(k.normatief_ev)}`} tone={k.bovenmatig > 0 ? "bad" : "good"} delta={k.bovenmatig > 0 ? "boven signaleringswaarde ·" : undefined} />
    </div>
  );
}

function Parameters() {
  const qc = useQueryClient();
  const q = useQuery<{ code: string; omschrijving: string; standaard: number; waarde: number; aangepast: boolean }[]>({
    queryKey: ["kg-parameters"], queryFn: () => api.get("/api/kengetallen/parameters") });
  const [edit, setEdit] = useState<Record<string, string>>({});
  const zet = useMutation({ mutationFn: ({ code, waarde }: { code: string; waarde: string | null }) =>
    api.put(`/api/kengetallen/parameters/${code}`, { waarde: waarde === null || waarde === "" ? null : waarde.replace(",", ".") }),
    onSuccess: () => qc.invalidateQueries() });
  return (
    <Card>
      <CardHeader title="Parameters en signaleringswaarden" sub="Standaarden zijn startwaarden — controleer ze met de actuele publicatie van de Inspectie." />
      <table className="w-full text-[12.5px]">
        <tbody>{q.data?.map((p) => (
          <tr key={p.code} className="border-t border-line">
            <td className="px-5 py-1.5">{p.omschrijving}{p.aangepast && <span className="ml-1"><Badge tone="brand">aangepast</Badge></span>}</td>
            <td className="w-32"><input className={inputCls} value={edit[p.code] ?? String(p.waarde)} onChange={(e) => setEdit({ ...edit, [p.code]: e.target.value })}
              onBlur={() => edit[p.code] !== undefined && edit[p.code] !== String(p.waarde) && zet.mutate({ code: p.code, waarde: edit[p.code] })} /></td>
            <td className="whitespace-nowrap pr-5 text-right text-muted">standaard {p.standaard.toLocaleString("nl-NL")}
              {p.aangepast && <Button size="sm" variant="ghost" onClick={() => { setEdit({ ...edit, [p.code]: String(p.standaard) }); zet.mutate({ code: p.code, waarde: null }); }}>herstel</Button>}</td>
          </tr>))}</tbody>
      </table>
      <div className="px-5 pb-3"><Fout error={zet.error} /></div>
    </Card>
  );
}

function BalansImport() {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [jaar, setJaar] = useState(new Date().getFullYear() + 1);
  const [res, setRes] = useState<any>(null);
  const m = useMutation({
    mutationFn: async () => {
      const fd = new FormData(); fd.append("file", file!); fd.append("jaar", String(jaar));
      const r = await fetch("/api/kengetallen/balans/import", { method: "POST", credentials: "include", body: fd });
      const j = await r.json(); if (!r.ok) throw new Error(j.detail ?? r.statusText); return j;
    }, onSuccess: (r) => { setRes(r); qc.invalidateQueries(); } });
  return (
    <Card>
      <CardHeader title="Beginbalans" sub="CSV/Excel: grootboek, bedrag (debet +) of debet/credit. Per 1 januari van het jaar." />
      <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <input type="file" accept=".xlsx,.csv" className="text-[13px]" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <Field label="Jaar"><input type="number" className={inputCls} value={jaar} onChange={(e) => setJaar(Number(e.target.value))} /></Field>
        <Button type="submit" size="sm" disabled={!file || m.isPending}>Importeren</Button>
        <Fout error={m.error} />
        {res && (res.geimporteerd
          ? <p className="text-[12.5px]"><Badge tone={res.in_balans ? "good" : "warn"}>{res.in_balans ? "sluitend" : `niet sluitend (${eur0(res.controle_som)})`}</Badge> {res.regels} rekeningen</p>
          : <p className="text-[12.5px]"><Badge tone="bad">{res.aantal_fouten} fouten</Badge> {res.fouten?.[0]?.tekst}</p>)}
      </form>
    </Card>
  );
}

export default function Kengetallen() {
  const { huidig } = usePrognose();
  const q = useQuery<KG>({ queryKey: ["kengetallen", huidig?.id], queryFn: () => api.get(`/api/prognoses/${huidig!.id}/kengetallen`), enabled: !!huidig });
  const k = q.data;
  return (
    <>
      <PageTitle title="Kengetallen" sub="Liquiditeit, solvabiliteit en de signaleringswaarde bovenmatig eigen vermogen — op de beginbalans, geprojecteerd met de prognose." right={<PrognoseKiezer />} />
      <div className="space-y-5">
        {!huidig ? <Empty>Nog geen prognose.</Empty> : !k ? <Spinner /> : !k.balans ? <Empty>{k.melding}</Empty> : (
          <>
            <KengetalTegels k={k} />
            <div className="grid gap-5 lg:grid-cols-3">
              <Card className="lg:col-span-2">
                <CardHeader title="Liquiditeit geprojecteerd" sub="(vlottende activa excl. liquide middelen + liquide middelen volgens prognose) / kortlopende schulden; balansposten verder constant" />
                <div className="px-5 pb-4 pt-3">
                  <MultiLineChart hoogte={220} format={(n) => nl2(n)} as={(n) => n.toLocaleString("nl-NL", { maximumFractionDigits: 2 })}
                    referenties={[{ y: k.parameters.liquiditeit_signaal, label: `Signaleringswaarde ${nl2(k.parameters.liquiditeit_signaal)}` }]}
                    reeksen={[{ naam: "Current ratio", kleur: REEKS_KLEUREN[0], punten: k.current_ratio_reeks.map((p) => ({ x: p.periode, y: p.waarde })) }]} />
                </div>
              </Card>
              <Card>
                <CardHeader title="Signalen" />
                <div className="space-y-2 p-5 text-[13px]">
                  {k.signalen.length === 0 ? <p className="text-muted">Geen signalen.</p> : k.signalen.map((s) => (
                    <p key={s.code}><Badge tone={s.code === "BOVENMATIG_EV" ? "warn" : "bad"}>⚠ {s.code.toLowerCase().replace(/_/g, " ")}</Badge> <span className="text-ink-soft">{s.tekst}</span></p>))}
                  <table className="mt-3 w-full text-[12px] tnum"><tbody>
                    {[["Publiek eigen vermogen", k.publiek_ev], ["Normatief eigen vermogen", k.normatief_ev], ["Totale baten (jaar 1)", k.totale_baten],
                      ["Aanschafwaarde gebouwen", k.balans.aanschafwaarde_gebouwen], ["Boekwaarde overige MVA", k.balans.boekwaarde_overige_mva]].map(([l, v]) => (
                      <tr key={l as string} className="border-t border-line"><td className="py-1 text-ink-soft">{l}</td><td className="text-right">€ {eur0(v as number)}</td></tr>))}
                  </tbody></table>
                </div>
              </Card>
            </div>
          </>
        )}
        <div className="grid gap-5 lg:grid-cols-3">
          <div className="lg:col-span-2"><Parameters /></div>
          <BalansImport />
        </div>
      </div>
    </>
  );
}
