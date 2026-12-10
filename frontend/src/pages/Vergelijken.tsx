import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { MultiLineChart, REEKS_KLEUREN } from "../components/charts";
import { datumNL, eur0, inputCls, inputW, OrgSelect, PageTitle } from "../components/form";
import { Card, CardHeader, Empty, Spinner, StatTile } from "../components/ui";
import { usePrognose } from "../prognose";

interface Rij { sleutel: string | number | null; naam: string; a: number; b: number; verschil: number }
interface Res { a: { naam: string }; b: { naam: string }; categorieen: Rij[]; herkomsten: Rij[];
  saldo_a: { periode: string; beschikbaar: number }[]; saldo_b: { periode: string; beschikbaar: number }[];
  laagste_a: { datum: string; saldo: number }; laagste_b: { datum: string; saldo: number } }

function Tabel({ titel, rijen, a, b }: { titel: string; rijen: Rij[]; a: string; b: string }) {
  return (
    <Card>
      <CardHeader title={titel} sub="Gesorteerd op grootste afwijking (B − A) over de horizon" />
      <table className="w-full text-[12.5px] tnum">
        <thead className="text-left text-muted"><tr><th className="px-5 py-2 font-medium" /><th className="text-right font-medium">{a}</th>
          <th className="text-right font-medium">{b}</th><th className="pr-5 text-right font-medium">Verschil</th></tr></thead>
        <tbody>{rijen.map((r) => (
          <tr key={String(r.sleutel)} className="border-t border-line"><td className="px-5 py-1.5">{r.naam}</td>
            <td className="text-right">{eur0(r.a)}</td><td className="text-right">{eur0(r.b)}</td>
            <td className={`pr-5 text-right font-semibold ${r.verschil < 0 ? "text-bad" : r.verschil > 0 ? "text-good" : "text-muted"}`}>
              {r.verschil > 0 ? "+" : ""}{eur0(r.verschil)}</td></tr>
        ))}</tbody>
      </table>
    </Card>
  );
}

export default function Vergelijken() {
  const { prognoses } = usePrognose();
  const [params, setParams] = useSearchParams();
  const [org, setOrg] = useState<number | null>(null);
  const a = Number(params.get("a")) || prognoses[1]?.id || prognoses[0]?.id;
  const b = Number(params.get("b")) || prognoses[0]?.id;
  useEffect(() => { if (a && b && !params.get("a")) setParams({ a: String(a), b: String(b) }, { replace: true }); }, [a, b]);
  const q = useQuery<Res>({ queryKey: ["vergelijk", a, b, org], queryFn: () => api.get(`/api/prognoses/vergelijk?a=${a}&b=${b}${org ? `&org_unit_id=${org}` : ""}`), enabled: !!a && !!b });
  const kies = (k: "a" | "b") => (
    <select className={inputW("w-72")} value={k === "a" ? a : b} onChange={(e) => setParams({ a: String(k === "a" ? e.target.value : a), b: String(k === "b" ? e.target.value : b) })}>
      {prognoses.map((p) => <option key={p.id} value={p.id}>{p.naam}{p.status === "DEFINITIEF" ? " (definitief)" : ""}</option>)}
    </select>
  );
  if (prognoses.length < 2) return <><PageTitle title="Vergelijken" /><Empty>Er zijn minstens twee prognoses nodig (bv. een scenario naast de basis, of twee definitieve snapshots).</Empty></>;
  const d = q.data;
  return (
    <>
      <PageTitle title="Vergelijken" sub="Scenario naast basis, of twee snapshots: hoe dachten we er toen over?"
        right={<div className="flex flex-wrap items-center gap-2 text-[13px]"><span className="text-muted">A</span>{kies("a")}<span className="text-muted">B</span>{kies("b")}
          <div className="w-56"><OrgSelect value={org} onChange={setOrg} /></div></div>} />
      {!d ? <Spinner /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatTile label="Laagste punt A" value={`€ ${eur0(d.laagste_a.saldo)}`} sub={datumNL(d.laagste_a.datum)} />
            <StatTile label="Laagste punt B" value={`€ ${eur0(d.laagste_b.saldo)}`} sub={datumNL(d.laagste_b.datum)}
              tone={d.laagste_b.saldo < d.laagste_a.saldo ? "bad" : "good"} delta={`${d.laagste_b.saldo >= d.laagste_a.saldo ? "+" : ""}${eur0(d.laagste_b.saldo - d.laagste_a.saldo)}`} />
            <StatTile label="Eindsaldo A" value={`€ ${eur0(d.saldo_a.at(-1)?.beschikbaar)}`} />
            <StatTile label="Eindsaldo B" value={`€ ${eur0(d.saldo_b.at(-1)?.beschikbaar)}`}
              tone={(d.saldo_b.at(-1)?.beschikbaar ?? 0) < (d.saldo_a.at(-1)?.beschikbaar ?? 0) ? "bad" : "good"}
              delta={eur0((d.saldo_b.at(-1)?.beschikbaar ?? 0) - (d.saldo_a.at(-1)?.beschikbaar ?? 0))} />
          </div>
          <Card>
            <CardHeader title="Saldoverloop — direct beschikbaar, einde maand" />
            <div className="px-5 pb-4 pt-3">
              <MultiLineChart reeksen={[
                { naam: `A: ${d.a.naam}`, kort: "A", kleur: REEKS_KLEUREN[0], punten: d.saldo_a.map((p) => ({ x: p.periode, y: p.beschikbaar })) },
                { naam: `B: ${d.b.naam}`, kort: "B", kleur: REEKS_KLEUREN[1], punten: d.saldo_b.map((p) => ({ x: p.periode, y: p.beschikbaar })) },
              ]} />
            </div>
          </Card>
          <div className="grid gap-5 lg:grid-cols-2">
            <Tabel titel="Afwijking per kasstroomcategorie" rijen={d.categorieen} a="A" b="B" />
            <Tabel titel="Afwijking per herkomst" rijen={d.herkomsten} a="A" b="B" />
          </div>
        </div>
      )}
    </>
  );
}
