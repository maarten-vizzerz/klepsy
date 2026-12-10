import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { SaldoChart, type SaldoData } from "../components/charts";
import { datumNL, eur0, PageTitle } from "../components/form";
import { Badge, Button, Empty, Spinner } from "../components/ui";
import { usePrognose } from "../prognose";
import { type KG, KengetalTegels } from "./Kengetallen";
import { PrognoseKiezer } from "./Liquiditeit";

interface Ov { perioden: string[]; rijen: { naam: string; kinderen: { naam: string; waarden: Record<string, number> }[]; totaal: Record<string, number> }[];
  mutatie: Record<string, number>; begin: Record<string, number>; eind: Record<string, number> }

/** Bestuursrapportage: printvriendelijk (Afdrukken → Opslaan als PDF). */
export default function Rapport() {
  const { huidig } = usePrognose();
  const id = huidig?.id;
  const ov = useQuery<Ov>({ queryKey: ["overzicht", id], queryFn: () => api.get(`/api/prognoses/${id}/overzicht?per=jaar`), enabled: !!id });
  const saldo = useQuery<SaldoData & { signaleringen: { code: string; tekst: string }[] }>({ queryKey: ["saldo", id, null], queryFn: () => api.get(`/api/prognoses/${id}/saldo`), enabled: !!id });
  const kg = useQuery<KG>({ queryKey: ["kengetallen", id], queryFn: () => api.get(`/api/prognoses/${id}/kengetallen`), enabled: !!id });
  if (!huidig) return <Empty>Nog geen prognose.</Empty>;
  const o = ov.data;
  const td = "px-2 py-1 text-right tnum";
  return (
    <div className="rapport">
      <div className="print:hidden"><PageTitle title="Rapportage" sub="Bestuursrapportage van de gekozen prognose. Afdrukken en als PDF opslaan; of exporteer naar Excel."
        right={<div className="flex gap-2"><PrognoseKiezer />
          <a href={`/api/prognoses/${id}/export.xlsx`} className="focusable rounded-lg border border-line bg-surface px-3.5 py-2 text-[13.5px] text-ink-soft hover:bg-plane">Excel ↓</a>
          <Button onClick={() => window.print()}>Afdrukken / PDF</Button></div>} /></div>

      <div className="space-y-6 rounded-2xl bg-surface p-8 print:p-0">
        <header className="flex items-end justify-between border-b border-line pb-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Liquiditeitsprognose</p>
            <h1 className="font-display text-[26px] font-semibold tracking-tight">{huidig.naam}</h1>
            <p className="text-[13px] text-ink-soft">Peildatum {datumNL(huidig.peildatum)} · horizon tot {datumNL(huidig.einddatum)}</p>
          </div>
          <Badge tone={huidig.status === "DEFINITIEF" ? "good" : "warn"}>{huidig.status === "DEFINITIEF" ? "definitief" : "concept — niet vastgesteld"}</Badge>
        </header>

        {saldo.data ? (
          <section className="break-inside-avoid">
            <h2 className="mb-2 text-[16px] font-semibold">Saldoverloop (direct beschikbaar)</h2>
            <SaldoChart data={saldo.data} />
            {saldo.data.signaleringen.length > 0 && <ul className="mt-2 list-disc pl-5 text-[12.5px] text-ink-soft">{saldo.data.signaleringen.map((s, i) => <li key={i}>{s.tekst}</li>)}</ul>}
          </section>
        ) : <Spinner />}

        {kg.data?.balans && (
          <section className="break-inside-avoid">
            <h2 className="mb-2 text-[16px] font-semibold">Kengetallen</h2>
            <KengetalTegels k={kg.data} />
            {kg.data.signalen.length > 0 && <ul className="mt-2 list-disc pl-5 text-[12.5px] text-ink-soft">{kg.data.signalen.map((s) => <li key={s.code}>{s.tekst}</li>)}</ul>}
          </section>
        )}

        {o && (
          <section className="break-inside-avoid">
            <h2 className="mb-2 text-[16px] font-semibold">Kasstroomoverzicht (directe methode)</h2>
            <table className="w-full text-[12.5px]">
              <thead><tr className="border-b border-line text-muted"><th className="py-1.5 text-left font-medium">€</th>{o.perioden.map((p) => <th key={p} className={`${td} font-medium`}>{p}</th>)}</tr></thead>
              <tbody>
                <tr className="text-ink-soft"><td className="py-1">Liquide middelen begin</td>{o.perioden.map((p) => <td key={p} className={td}>{eur0(o.begin[p])}</td>)}</tr>
                {o.rijen.map((r) => [
                  ...r.kinderen.map((k) => <tr key={r.naam + k.naam}><td className="py-0.5 pl-4 text-ink-soft">{k.naam}</td>{o.perioden.map((p) => <td key={p} className={td}>{eur0(k.waarden[p])}</td>)}</tr>),
                  <tr key={r.naam} className="border-b border-line font-semibold"><td className="py-1">{r.naam}</td>{o.perioden.map((p) => <td key={p} className={td}>{eur0(r.totaal[p])}</td>)}</tr>,
                ])}
                <tr className="font-semibold"><td className="py-1">Mutatie liquide middelen</td>{o.perioden.map((p) => <td key={p} className={td}>{eur0(o.mutatie[p])}</td>)}</tr>
                <tr className="border-t-2 border-ink/30 font-semibold"><td className="py-1">Liquide middelen eind</td>{o.perioden.map((p) => <td key={p} className={td}>{eur0(o.eind[p])}</td>)}</tr>
              </tbody>
            </table>
            <p className="mt-2 text-[11.5px] text-muted">Jaren zijn de delen van de horizon na de peildatum. Liquide middelen inclusief spaarrekeningen.</p>
          </section>
        )}

        {huidig.netting && (
          <section className="break-inside-avoid text-[12.5px] text-ink-soft">
            <h2 className="mb-1 text-[16px] font-semibold text-ink">Totstandkoming</h2>
            <p>Begroting vertaald met kasstroompatronen, opgemaakt door realisatie ({Object.entries(huidig.netting.opgemaakt).map(([k, v]) => `${k.toLowerCase().replace("_", " ")} € ${eur0(v)}`).join(", ") || "geen"}),
              {" "}{huidig.netting.open_posten} open posten en {huidig.netting.verplichtingstermijnen} contracttermijnen.
              {huidig.meldingen ? ` Er zijn ${huidig.meldingen} inrichtingsmeldingen (bv. regels zonder patroon).` : ""}</p>
          </section>
        )}
        <footer className="border-t border-line pt-3 text-[11px] text-muted">Klepsy · gegenereerd {new Date().toLocaleString("nl-NL")}</footer>
      </div>
    </div>
  );
}
