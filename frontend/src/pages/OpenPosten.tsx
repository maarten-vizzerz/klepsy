import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { datumNL, eur0, Field, Fout, inputCls, inputW, PageTitle } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty } from "../components/ui";

interface Post { id: number; soort: string; relatie_naam: string | null; factuurnummer: string | null; factuurdatum: string | null;
  vervaldatum: string | null; bedrag_open: number; verwachte_betaaldatum: string | null; dagen_vervallen: number; ouderdom: string;
  betaald_mutatie_id: number | null }
interface Res { peildatum: string | null; posten: Post[]; momentopnamen: string[]; ouderdom: { soort: string; bucket: string; bedrag: number }[] }

function Verwacht({ p }: { p: Post }) {
  const qc = useQueryClient();
  const [v, setV] = useState(p.verwachte_betaaldatum ?? "");
  const m = useMutation({ mutationFn: () => api.put(`/api/realisatie/open-posten/${p.id}`, { verwachte_betaaldatum: v || null }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["open-posten"] }) });
  return (
    <input type="date" className="rounded border border-line px-1.5 py-0.5 text-[12px]" value={v}
      onChange={(e) => setV(e.target.value)} onBlur={() => v !== (p.verwachte_betaaldatum ?? "") && m.mutate()} title="Verwachte betaaldatum (override)" />
  );
}

export default function OpenPosten() {
  const qc = useQueryClient();
  const [pd, setPd] = useState<string | null>(null);
  const q = useQuery<Res>({ queryKey: ["open-posten", pd], queryFn: () => api.get(`/api/realisatie/open-posten${pd ? `?peildatum=${pd}` : ""}`) });
  const [file, setFile] = useState<File | null>(null);
  const [peil, setPeil] = useState(new Date().toISOString().slice(0, 10));
  const [overslaan, setOverslaan] = useState(false);
  const [res, setRes] = useState<any>(null);
  const imp = useMutation({
    mutationFn: async () => {
      const fd = new FormData(); fd.append("file", file!); fd.append("peildatum", peil); fd.append("overslaan", String(overslaan));
      const r = await fetch("/api/realisatie/open-posten/import", { method: "POST", credentials: "include", body: fd });
      const j = await r.json(); if (!r.ok) throw new Error(j.detail ?? r.statusText); return j;
    },
    onSuccess: (r) => { setRes(r); setPd(null); qc.invalidateQueries(); },
  });
  const d = q.data;
  const buckets = Array.from(new Set(d?.ouderdom.map((o) => o.bucket)));
  return (
    <>
      <PageTitle title="Open posten" sub="Momentopname van debiteuren en crediteuren; ze verschijnen als kasstroom op de (verwachte) betaaldatum en maken de begroting op." />
      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title={d?.peildatum ? `Ouderdomsanalyse per ${datumNL(d.peildatum)}` : "Ouderdomsanalyse"}
            right={d && d.momentopnamen.length > 1 ? <select className={inputW("w-44")} value={pd ?? d.peildatum ?? ""} onChange={(e) => setPd(e.target.value)}>
              {d.momentopnamen.map((m) => <option key={m} value={m}>{datumNL(m)}</option>)}</select> : undefined} />
          {!d?.peildatum ? <div className="p-5"><Empty>Nog geen open posten geïmporteerd.</Empty></div> : (
            <div className="p-5">
              <table className="w-full text-[12.5px] tnum">
                <thead className="text-left text-muted"><tr><th className="font-medium" />{buckets.map((b) => <th key={b} className="text-right font-medium">{b}</th>)}<th className="text-right font-medium">Totaal</th></tr></thead>
                <tbody>{["DEBITEUR", "CREDITEUR"].map((s) => {
                  const rij = d.ouderdom.filter((o) => o.soort === s);
                  return <tr key={s} className="border-t border-line"><td className="py-1.5 font-medium">{s === "DEBITEUR" ? "Debiteuren" : "Crediteuren"}</td>
                    {rij.map((o) => <td key={o.bucket} className="text-right">{eur0(o.bedrag)}</td>)}<td className="text-right font-semibold">{eur0(rij.reduce((a, o) => a + o.bedrag, 0))}</td></tr>;
                })}</tbody>
              </table>
            </div>
          )}
        </Card>
        <Card>
          <CardHeader title="Importeren" sub="CSV/Excel: soort, relatie_naam, factuurnummer, factuurdatum, vervaldatum, bedrag_open, [grootboek, kostenplaats]" />
          <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); imp.mutate(); }}>
            <input type="file" accept=".xlsx,.csv" className="text-[13px]" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <Field label="Peildatum van de momentopname" hint="Vervangt een eerdere import met dezelfde peildatum"><input type="date" className={inputCls} value={peil} onChange={(e) => setPeil(e.target.value)} /></Field>
            <label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={overslaan} onChange={(e) => setOverslaan(e.target.checked)} /> foute regels overslaan</label>
            <Button type="submit" disabled={!file || imp.isPending}>Importeren</Button>
            <Fout error={imp.error} />
            {res && (res.geimporteerd ? <p className="text-[12.5px]"><Badge tone="good">{res.posten} posten</Badge> {res.overgeslagen ? `${res.overgeslagen} overgeslagen` : ""}</p>
              : <div className="text-[12px]"><Badge tone="bad">{res.aantal_fouten} fouten</Badge>
                <ul className="mt-1 list-disc pl-4">{res.fouten.slice(0, 8).map((f: any, i: number) => <li key={i}>regel {f.regel}, {f.kolom}: {f.tekst}</li>)}</ul></div>)}
          </form>
        </Card>
        {d?.posten.length ? (
          <Card className="lg:col-span-3">
            <CardHeader title="Posten" sub="Pas de verwachte betaaldatum aan voor bv. een bekende late betaler." />
            <table className="w-full text-[12.5px]">
              <thead className="text-left text-muted"><tr><th className="px-5 py-2 font-medium">Soort</th><th className="font-medium">Relatie</th><th className="font-medium">Factuur</th>
                <th className="font-medium">Vervaldatum</th><th className="font-medium">Ouderdom</th><th className="text-right font-medium">Open</th><th className="pl-4 font-medium">Verwacht</th><th className="pr-5 font-medium">Status</th></tr></thead>
              <tbody>{d.posten.map((p) => (
                <tr key={p.id} className="border-t border-line">
                  <td className="px-5 py-1.5">{p.soort === "DEBITEUR" ? "deb" : "cred"}</td><td>{p.relatie_naam}</td><td className="font-mono text-[12px]">{p.factuurnummer}</td>
                  <td>{datumNL(p.vervaldatum)}</td><td>{p.dagen_vervallen > 0 ? <Badge tone={p.dagen_vervallen > 60 ? "bad" : "warn"}>{p.ouderdom}</Badge> : <span className="text-muted">{p.ouderdom}</span>}</td>
                  <td className="text-right tnum">{eur0(p.bedrag_open)}</td><td className="pl-4"><Verwacht p={p} /></td>
                  <td className="pr-5">{p.betaald_mutatie_id ? <Badge tone="good">betaald</Badge> : null}</td>
                </tr>
              ))}</tbody>
            </table>
          </Card>
        ) : null}
      </div>
    </>
  );
}
