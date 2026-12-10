import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, eur } from "../api";
import { Field, Fout, inputCls, inputW, PageTitle } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty } from "../components/ui";
import { confirmEn } from "./Prognoses";

interface Versie { id: number; naam: string; basisjaar: number; horizon_jaren: number; status: string; regels: number }
interface ImportRes { geimporteerd: boolean; regels_gelezen: number; regels_overgeslagen: number; aantal_fouten: number;
  fouten: { regel: number; kolom: string; waarde: string; tekst: string; voorstel: string }[];
  begrotingsregels?: number; bedragen?: number; aangemaakt?: { kostendragers: string[]; subsidies: string[] } }

function Totalen({ vid }: { vid: number }) {
  const q = useQuery<{ jaar: number; baten: number; lasten: number; saldo: number }[]>({ queryKey: ["totalen", vid], queryFn: () => api.get(`/api/begrotingen/${vid}/totalen`) });
  if (!q.data?.length) return null;
  return (
    <table className="mt-2 w-full text-[12.5px] tnum">
      <thead className="text-left text-muted"><tr><th className="font-medium">Jaar</th><th className="text-right font-medium">Baten</th><th className="text-right font-medium">Lasten</th><th className="text-right font-medium">Saldo</th></tr></thead>
      <tbody>{q.data.map((t) => <tr key={t.jaar} className="border-t border-line"><td className="py-1">{t.jaar}</td><td className="text-right">{eur(t.baten)}</td><td className="text-right">{eur(t.lasten)}</td><td className="text-right font-medium">{eur(t.saldo)}</td></tr>)}</tbody>
    </table>
  );
}

export default function Begrotingen() {
  const qc = useQueryClient();
  const versies = useQuery<Versie[]>({ queryKey: ["begrotingen"], queryFn: () => api.get("/api/begrotingen") });
  const [nieuw, setNieuw] = useState({ naam: "", basisjaar: new Date().getFullYear() + 1, horizon_jaren: 4 });
  const [bestand, setBestand] = useState<Record<number, File | null>>({});
  const [onbekend, setOnbekend] = useState("weigeren");
  const [res, setRes] = useState<Record<number, ImportRes>>({});
  const maak = useMutation({ mutationFn: () => api.post("/api/begrotingen", nieuw), onSuccess: () => { qc.invalidateQueries({ queryKey: ["begrotingen"] }); setNieuw({ ...nieuw, naam: "" }); } });
  const imp = useMutation({
    mutationFn: ({ vid, file }: { vid: number; file: File }) => api.upload(`/api/begrotingen/${vid}/import?onbekend=${onbekend}`, file),
    onSuccess: (r: ImportRes, { vid }) => { setRes({ ...res, [vid]: r }); qc.invalidateQueries(); },
  });
  const del = useMutation({ mutationFn: (vid: number) => api.del(`/api/begrotingen/${vid}`), onSuccess: () => qc.invalidateQueries() });

  return (
    <>
      <PageTitle title="Begrotingen" sub="Import in het uitwisselformaat (gelijk aan de Futuro-export): schema, grootboek, kostenplaats, kostendrager, subsidie, jaar, maand, bedrag, looncomponent." />
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          {versies.data?.length === 0 && <Empty>Nog geen begrotingsversies.</Empty>}
          {versies.data?.map((v) => {
            const r = res[v.id];
            return (
              <Card key={v.id}>
                <CardHeader title={v.naam} sub={`${v.basisjaar}–${v.basisjaar + v.horizon_jaren - 1} · ${v.regels} begrotingsregels`}
                  right={<div className="flex gap-1.5">
                    <a className="focusable rounded-lg border border-line px-2.5 py-1.5 text-[13px] text-ink-soft hover:bg-plane" href={`/api/begrotingen/${v.id}/sjabloon`}>Excel ↓</a>
                    <Button size="sm" variant="ghost" onClick={() => confirmEn(`"${v.naam}" verwijderen?`, () => del.mutate(v.id))}>✕</Button></div>} />
                <div className="space-y-3 p-5">
                  <div className="flex flex-wrap items-end gap-2">
                    <input type="file" accept=".xlsx,.csv" className="text-[13px]" onChange={(e) => setBestand({ ...bestand, [v.id]: e.target.files?.[0] ?? null })} />
                    <select className={inputW("w-auto")} value={onbekend} onChange={(e) => setOnbekend(e.target.value)} title="Wat te doen met onbekende sleutels">
                      <option value="weigeren">Bij fouten: niets importeren</option>
                      <option value="overslaan">Foute regels overslaan</option>
                      <option value="aanmaken">Onbekende dimensies aanmaken</option>
                    </select>
                    <Button size="sm" disabled={!bestand[v.id] || imp.isPending} onClick={() => imp.mutate({ vid: v.id, file: bestand[v.id]! })}>Importeren</Button>
                  </div>
                  <p className="text-[12px] text-muted">De import vervangt alle regels van deze versie. Lege maand = jaarbedrag, gelijk verdeeld (restcent in december). Lasten negatief, baten positief.</p>
                  {r && (
                    <div className="rounded-lg border border-line bg-plane p-3 text-[12.5px]">
                      <p>
                        {r.geimporteerd ? <Badge tone="good">geïmporteerd</Badge> : <Badge tone="bad">niet geïmporteerd</Badge>}{" "}
                        {r.regels_gelezen} regels gelezen, {r.regels_overgeslagen} overgeslagen
                        {r.geimporteerd && `, ${r.begrotingsregels} begrotingsregels / ${r.bedragen} maandbedragen`}
                        {r.aangemaakt && (r.aangemaakt.subsidies.length + r.aangemaakt.kostendragers.length > 0) &&
                          ` · aangemaakt: ${[...r.aangemaakt.kostendragers, ...r.aangemaakt.subsidies].join(", ")}`}
                      </p>
                      {r.fouten.length > 0 && (
                        <table className="mt-2 w-full">
                          <thead className="text-left text-muted"><tr><th className="font-medium">Regel</th><th className="font-medium">Kolom</th><th className="font-medium">Waarde</th><th className="font-medium">Fout</th><th className="font-medium">Voorstel</th></tr></thead>
                          <tbody>{r.fouten.slice(0, 100).map((f, i) => <tr key={i} className="border-t border-line"><td className="py-1">{f.regel}</td><td>{f.kolom}</td><td className="font-mono">{f.waarde}</td><td>{f.tekst}</td><td className="text-muted">{f.voorstel}</td></tr>)}</tbody>
                        </table>
                      )}
                      {r.aantal_fouten > 100 && <p className="mt-1 text-muted">… en nog {r.aantal_fouten - 100} fouten</p>}
                    </div>
                  )}
                  <Totalen vid={v.id} />
                </div>
              </Card>
            );
          })}
          <Fout error={imp.error || del.error} />
        </div>
        <Card>
          <CardHeader title="Nieuwe begrotingsversie" />
          <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
            <Field label="Naam"><input className={inputCls} required value={nieuw.naam} onChange={(e) => setNieuw({ ...nieuw, naam: e.target.value })} /></Field>
            <Field label="Basisjaar"><input type="number" className={inputCls} value={nieuw.basisjaar} onChange={(e) => setNieuw({ ...nieuw, basisjaar: Number(e.target.value) })} /></Field>
            <Field label="Horizon (jaren)"><input type="number" min={1} max={10} className={inputCls} value={nieuw.horizon_jaren} onChange={(e) => setNieuw({ ...nieuw, horizon_jaren: Number(e.target.value) })} /></Field>
            <Fout error={maak.error} />
            <Button type="submit">Aanmaken</Button>
          </form>
        </Card>
      </div>
    </>
  );
}
