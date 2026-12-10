import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import { SaldoChart, type SaldoData } from "../components/charts";
import { datumNL, eur0, OrgSelect, PageTitle, periodeLabel } from "../components/form";
import { Badge, Card, CardHeader, Empty, Spinner, StatTile } from "../components/ui";
import { usePrognose } from "../prognose";
import { PrognoseKiezer } from "./Liquiditeit";
import { type KG, KengetalTegels } from "./Kengetallen";

interface Saldo extends SaldoData {
  beginsaldo: number;
  maanden: { periode: string; ontvangsten: number; uitgaven: number; saldo: number; beschikbaar: number; laagste: number }[];
  signaleringen: { code: string; datum: string | null; saldo: number | null; tekst: string }[];
  meldingen: number;
}

const SIGNAAL: Record<string, { label: string; tone: "bad" | "warn" }> = {
  ONDER_MINIMUM: { label: "Onder minimum", tone: "warn" },
  KREDIETLIMIET_OVERSCHREDEN: { label: "Kredietlimiet", tone: "bad" },
  SALDO_VEROUDERD: { label: "Saldo verouderd", tone: "warn" },
  GEEN_BEGINSALDO: { label: "Geen beginsaldo", tone: "bad" },
};

export default function Dashboard() {
  const { huidig, orgUnitId, setOrgUnitId } = usePrognose();
  const saldo = useQuery<Saldo>({
    queryKey: ["saldo", huidig?.id, orgUnitId],
    queryFn: () => api.get(`/api/prognoses/${huidig!.id}/saldo${orgUnitId ? `?org_unit_id=${orgUnitId}` : ""}`),
    enabled: !!huidig,
  });
  const kg = useQuery<KG>({ queryKey: ["kengetallen", huidig?.id], queryFn: () => api.get(`/api/prognoses/${huidig!.id}/kengetallen`), enabled: !!huidig });
  const meld = useQuery<{ per_code: Record<string, number> }>({
    queryKey: ["meldingen", huidig?.id],
    queryFn: () => api.get(`/api/prognoses/${huidig!.id}/meldingen`),
    enabled: !!huidig,
  });

  if (!huidig)
    return (
      <>
        <PageTitle title="Dashboard" />
        <Empty>
          Nog geen prognose. Importeer <Link className="text-brand-700 underline" to="/stamdata">stamdata</Link> en een{" "}
          <Link className="text-brand-700 underline" to="/begrotingen">begroting</Link>, en maak een{" "}
          <Link className="text-brand-700 underline" to="/prognoses">prognose</Link>.
        </Empty>
      </>
    );

  const s = saldo.data;
  const laatste = s?.maanden[s.maanden.length - 1];
  return (
    <>
      <PageTitle title="Dashboard" sub={`${huidig.naam} · peildatum ${datumNL(huidig.peildatum)}`}
        right={<div className="flex gap-2"><PrognoseKiezer /><div className="w-64"><OrgSelect value={orgUnitId} onChange={setOrgUnitId} /></div></div>} />
      {orgUnitId && (
        <p className="-mt-3 mb-4 text-[12.5px] text-muted">
          Filter actief: alleen de kasstromen van deze eenheid, op het beginsaldo van de hele organisatie.
        </p>
      )}
      {!s ? <Spinner /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatTile label="Beginsaldo" value={`€ ${eur0(s.begin_beschikbaar)}`} sub={`direct beschikbaar · ${datumNL(s.peildatum)}`} />
            <StatTile label="Laagste punt" value={`€ ${eur0(s.laagste.saldo)}`} sub={datumNL(s.laagste.datum)}
              tone={s.minimum !== null && s.laagste.saldo < s.minimum ? "bad" : "neutral"} delta={s.minimum !== null && s.laagste.saldo < s.minimum ? "onder minimum ·" : undefined} />
            <StatTile label="Eindsaldo" value={`€ ${eur0(laatste?.beschikbaar)}`} sub={datumNL(s.einddatum)} />
            <StatTile label="Minimumsaldo" value={s.minimum === null ? "–" : `€ ${eur0(s.minimum)}`}
              sub={`kredietlimiet € ${eur0(-s.ondergrens)}`} />
          </div>

          {kg.data?.balans && <KengetalTegels k={kg.data} />}

          <Card>
            <CardHeader title="Saldoverloop — direct beschikbaar" sub="Per dag; exclusief spaarrekeningen. Gestippeld: minimumsaldo en kredietlimiet." />
            <div className="px-5 pb-4 pt-3"><SaldoChart data={s} /></div>
          </Card>

          <div className="grid gap-5 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader title="Per maand" sub="Tabelweergave van de grafiek" />
              <div className="overflow-x-auto px-5 pb-4">
                <table className="w-full text-[12.5px] tnum">
                  <thead className="text-left text-muted">
                    <tr><th className="py-2 font-medium">Maand</th><th className="text-right font-medium">Ontvangsten</th>
                      <th className="text-right font-medium">Uitgaven</th><th className="text-right font-medium">Laagste</th>
                      <th className="text-right font-medium">Eind (beschikbaar)</th></tr>
                  </thead>
                  <tbody>
                    {s.maanden.map((m) => (
                      <tr key={m.periode} className="border-t border-line">
                        <td className="py-1.5">{periodeLabel(m.periode)}</td>
                        <td className="text-right">{eur0(m.ontvangsten)}</td>
                        <td className="text-right">{eur0(m.uitgaven)}</td>
                        <td className={`text-right ${s.minimum !== null && m.laagste < s.minimum ? "font-semibold text-bad" : ""}`}>{eur0(m.laagste)}</td>
                        <td className="text-right font-medium">{eur0(m.beschikbaar)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            <Card>
              <CardHeader title="Signaleringen" />
              <div className="space-y-2.5 px-5 py-4 text-[13px]">
                {s.signaleringen.length === 0 && <p className="text-muted">Geen saldosignaleringen.</p>}
                {s.signaleringen.map((g, i) => (
                  <div key={i} className="flex items-start gap-2">
                    <Badge tone={SIGNAAL[g.code]?.tone ?? "warn"}>⚠ {SIGNAAL[g.code]?.label ?? g.code}</Badge>
                    <span className="text-ink-soft">{g.tekst}{g.datum ? ` (${datumNL(g.datum)})` : ""}</span>
                  </div>
                ))}
                {kg.data?.signalen.map((s) => (
                  <div key={s.code} className="flex items-start gap-2">
                    <Badge tone={s.code === "BOVENMATIG_EV" ? "warn" : "bad"}>⚠ {s.code.toLowerCase().replace(/_/g, " ")}</Badge>
                    <span className="text-ink-soft">{s.tekst} — <Link to="/kengetallen" className="text-brand-700 underline">kengetallen</Link></span>
                  </div>
                ))}
                {meld.data && Object.entries(meld.data.per_code).map(([code, n]) => (
                  <div key={code} className="flex items-start gap-2">
                    <Badge tone={code === "GEEN_PATROON" ? "warn" : "bad"}>{code.replace(/_/g, " ").toLowerCase()}</Badge>
                    <span className="text-ink-soft">{n}× — zie <Link to="/patronen" className="text-brand-700 underline">patronen</Link></span>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
