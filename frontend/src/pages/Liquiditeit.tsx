import { Fragment, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { eur0, inputCls, inputW, OrgSelect, PageTitle, periodeLabel } from "../components/form";
import { Badge, Card, Drawer, Empty, Spinner } from "../components/ui";
import { usePrognose } from "../prognose";

interface Rij { categorie_id: number | null; account_id: number | null; herkomst: string | null; rekening: string; nummer: string;
  groep_pad: { id: number; code: string; naam: string }[]; waarden: Record<string, number> }
interface Kolom { key: string; label: string | null; type: "week" | "maand"; van: string; tot: string }
interface Matrix { kolommen: Kolom[]; perioden: string[]; rijen: Rij[]; saldo: Record<string, number> }
interface Categorie { id: number; parent_id: number | null; code: string; naam: string }
interface Cel { id: number; datum: string; bedrag: number; herkomst: string; herkomst_id: number | null; patroon: string | null;
  toewijzing_id: number | null; periode: string | null; kostenplaats: string | null }

export function PrognoseKiezer() {
  const { prognoses, huidig, kies } = usePrognose();
  return (
    <select className={inputW("w-64")} value={huidig?.id ?? ""} onChange={(e) => kies(Number(e.target.value))}>
      {prognoses.map((p) => <option key={p.id} value={p.id}>{p.naam}{p.status === "DEFINITIEF" ? " (definitief)" : ""}</option>)}
    </select>
  );
}

const som = (rijen: Rij[], p: string) => rijen.reduce((s, r) => s + (r.waarden[p] ?? 0), 0);
const groepVan = (r: Rij) => r.groep_pad[1] ?? r.groep_pad[r.groep_pad.length - 1] ?? { id: -1, code: "", naam: "Zonder verdichting" };

export default function Liquiditeit() {
  const { huidig, orgUnitId, setOrgUnitId } = usePrognose();
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [cel, setCel] = useState<{ titel: string; q: string } | null>(null);
  const [weken, setWeken] = useState(true);
  const matrix = useQuery<Matrix>({
    queryKey: ["matrix", huidig?.id, orgUnitId, weken],
    queryFn: () => api.get(`/api/prognoses/${huidig!.id}/matrix?weken=${weken}${orgUnitId ? `&org_unit_id=${orgUnitId}` : ""}`),
    enabled: !!huidig,
  });
  const cats = useQuery<Categorie[]>({ queryKey: ["categorieen"], queryFn: () => api.get("/api/kasstroomcategorieen") });
  const regels = useQuery<Cel[]>({ queryKey: ["cel", huidig?.id, cel?.q], queryFn: () => api.get(`/api/prognoses/${huidig!.id}/cel?${cel!.q}`), enabled: !!cel });

  // categorie-volgorde: ouders met hun kinderen
  const volgorde = useMemo(() => {
    const c = cats.data ?? [];
    const uit: { cat: Categorie | null; ouder: Categorie | null }[] = [];
    c.filter((x) => !x.parent_id).forEach((o) => {
      const kids = c.filter((k) => k.parent_id === o.id);
      if (kids.length) kids.forEach((k) => uit.push({ cat: k, ouder: o }));
      uit.push({ cat: o, ouder: null });
    });
    uit.push({ cat: null, ouder: null });
    return uit;
  }, [cats.data]);

  if (!huidig) return <><PageTitle title="Liquiditeitsbegroting" /><Empty>Nog geen prognose.</Empty></>;
  const m = matrix.data;
  const toggle = (k: string) => setOpen((s) => { const n = new Set(s); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const kol = new Map((m?.kolommen ?? []).map((k) => [k.key, k]));
  const kopLabel = (p: string) => kol.get(p)?.label ?? periodeLabel(p);
  const drill = (titel: string, p: string, extra: string) => {
    const k = kol.get(p)!;
    setCel({ titel: `${titel} · ${kopLabel(p)} (${k.van} – ${k.tot})`, q: `van=${k.van}&tot=${k.tot}${extra}${orgUnitId ? `&org_unit_id=${orgUnitId}` : ""}` });
  };
  const td = "px-2 py-1 text-right tnum whitespace-nowrap";
  const cell = (v: number, onClick?: () => void, extra = "") => (
    <td className={`${td} ${extra} ${onClick && v ? "cursor-pointer hover:bg-brand-50" : ""}`} onClick={v ? onClick : undefined}>
      {v ? eur0(v) : <span className="text-muted/50">·</span>}
    </td>
  );

  const ouderGetoond = new Set<number>();   // per render: kopregel per oudercategorie één keer
  return (
    <>
      <PageTitle title="Liquiditeitsbegroting" sub="Kasstromen per categorie, verdichting en rekening — begroting (na netting), open posten en verplichtingen. Klik op een bedrag voor de herkomst."
        right={<div className="flex items-center gap-2">
          <label className="flex items-center gap-1.5 whitespace-nowrap text-[13px] text-ink-soft"><input type="checkbox" checked={weken} onChange={(e) => setWeken(e.target.checked)} /> eerst per week</label>
          <PrognoseKiezer /><div className="w-64"><OrgSelect value={orgUnitId} onChange={setOrgUnitId} /></div></div>} />
      {!m ? <Spinner /> : (
        <Card className="overflow-hidden">
          <div className="max-h-[calc(100vh-220px)] overflow-auto">
            <table className="w-full border-separate border-spacing-0 text-[12.5px]">
              <thead className="sticky top-0 z-10 bg-surface">
                <tr>
                  <th className="sticky left-0 z-20 min-w-[300px] border-b border-line bg-surface px-3 py-2 text-left font-medium text-muted">€</th>
                  {m.kolommen.map((k) => <th key={k.key} title={`${k.van} – ${k.tot}`} className={`border-b border-line px-2 py-2 text-right font-medium ${k.type === "week" ? "text-brand-700" : "text-muted"}`}>{kopLabel(k.key)}</th>)}
                  <th className="border-b border-line px-3 py-2 text-right font-semibold text-ink-soft">Totaal</th>
                </tr>
              </thead>
              <tbody>
                {volgorde.map(({ cat, ouder }) => {
                  const rijen = m.rijen.filter((r) => r.categorie_id === (cat?.id ?? null));
                  const isOuder = cat !== null && !ouder && volgorde.some((v) => v.ouder?.id === cat.id);
                  if (isOuder) {
                    const kidIds = new Set(volgorde.filter((v) => v.ouder?.id === cat!.id).map((v) => v.cat!.id));
                    const alle = m.rijen.filter((r) => r.categorie_id !== null && (kidIds.has(r.categorie_id) || r.categorie_id === cat!.id));
                    if (!alle.length) return null;
                    return (
                      <tr key={`t${cat!.id}`} className="bg-plane font-semibold">
                        <td className="sticky left-0 bg-plane px-3 py-1.5">Totaal {cat!.naam.toLowerCase()}</td>
                        {m.perioden.map((p) => <td key={p} className={td}>{eur0(som(alle, p))}</td>)}
                        <td className={td}>{eur0(m.perioden.reduce((s, p) => s + som(alle, p), 0))}</td>
                      </tr>
                    );
                  }
                  if (!rijen.length) return null;
                  const kop = ouder && !ouderGetoond.has(ouder.id) ? (ouderGetoond.add(ouder.id), ouder) : null;
                  const groepen = new Map<number, { g: { code: string; naam: string }; rijen: Rij[] }>();
                  rijen.forEach((r) => { const g = groepVan(r); groepen.set(g.id, { g, rijen: [...(groepen.get(g.id)?.rijen ?? []), r] }); });
                  const ck = `c${cat?.id ?? "x"}`;
                  return (
                    <Fragment key={ck}>
                      {kop && <tr><td colSpan={m.perioden.length + 2} className="sticky left-0 bg-surface px-3 pb-1 pt-4 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">{kop.naam}</td></tr>}
                      <tr className="cursor-pointer font-semibold hover:bg-plane" onClick={() => toggle(ck)}>
                        <td className="sticky left-0 border-t border-line bg-surface px-3 py-1.5">{open.has(ck) ? "▾" : "▸"} {cat?.naam ?? "Niet ingedeeld"}</td>
                        {m.perioden.map((p) => <Fragment key={p}>{cell(som(rijen, p), () => drill(cat?.naam ?? "Niet ingedeeld", p, cat ? `&categorie_id=${cat.id}` : ""), "border-t border-line")}</Fragment>)}
                        <td className={`${td} border-t border-line`}>{eur0(m.perioden.reduce((s, p) => s + som(rijen, p), 0))}</td>
                      </tr>
                      {open.has(ck) && [...groepen.entries()].map(([gid, { g, rijen: gr }]) => {
                        const gk = `${ck}g${gid}`;
                        return (
                          <Fragment key={gk}>
                            <tr className="cursor-pointer text-ink-soft hover:bg-plane" onClick={() => toggle(gk)}>
                              <td className="sticky left-0 bg-surface py-1 pl-7 pr-3">{open.has(gk) ? "▾" : "▸"} {g.code} {g.naam}</td>
                              {m.perioden.map((p) => <td key={p} className={td}>{som(gr, p) ? eur0(som(gr, p)) : ""}</td>)}
                              <td className={td}>{eur0(m.perioden.reduce((s, p) => s + som(gr, p), 0))}</td>
                            </tr>
                            {open.has(gk) && gr.map((r) => (
                              <tr key={`${gk}a${r.account_id}`} className="text-ink-soft">
                                <td className="sticky left-0 truncate bg-surface py-1 pl-12 pr-3 text-[12px]">{r.rekening}</td>
                                {m.perioden.map((p) => <Fragment key={p}>{cell(r.waarden[p] ?? 0, () => drill(r.rekening, p, r.account_id ? `&account_id=${r.account_id}` : `&herkomst=${r.herkomst}`))}</Fragment>)}
                                <td className={td}>{eur0(m.perioden.reduce((s, p) => s + (r.waarden[p] ?? 0), 0))}</td>
                              </tr>
                            ))}
                          </Fragment>
                        );
                      })}
                    </Fragment>
                  );
                })}
                <tr className="font-semibold">
                  <td className="sticky left-0 border-t-2 border-ink/20 bg-surface px-3 py-2">Netto kasstroom</td>
                  {m.perioden.map((p) => <td key={p} className={`${td} border-t-2 border-ink/20`}>{eur0(som(m.rijen, p))}</td>)}
                  <td className={`${td} border-t-2 border-ink/20`}>{eur0(m.perioden.reduce((s, p) => s + som(m.rijen, p), 0))}</td>
                </tr>
                <tr className="font-semibold text-brand-800">
                  <td className="sticky left-0 bg-surface px-3 py-2">Eindsaldo (direct beschikbaar)</td>
                  {m.perioden.map((p) => <td key={p} className={td}>{eur0(m.saldo[p])}</td>)}
                  <td />
                </tr>
              </tbody>
            </table>
          </div>
        </Card>
      )}
      <Drawer open={!!cel} onClose={() => setCel(null)} title={cel?.titel ?? ""} width="max-w-3xl">
        {regels.isLoading ? <Spinner /> : (
          <table className="w-full text-[12.5px]">
            <thead className="text-left text-muted">
              <tr><th className="py-1.5 font-medium">Datum</th><th className="font-medium">Herkomst</th><th className="font-medium">Patroon</th>
                <th className="font-medium">Periode</th><th className="font-medium">Kostenplaats</th><th className="text-right font-medium">Bedrag</th></tr>
            </thead>
            <tbody>
              {regels.data?.map((r) => (
                <tr key={r.id} className="border-t border-line">
                  <td className="py-1.5 tnum">{r.datum}</td>
                  <td><Badge tone={r.herkomst === "BEGROTING" ? "info" : r.herkomst === "AFGELEID" ? "brand" : r.herkomst === "OPEN_POST" ? "warn" : r.herkomst === "VERPLICHTING" ? "good" : "neutral"}>{r.herkomst.toLowerCase()}</Badge>
                    {r.herkomst_id ? <span className="ml-1 text-muted">#{r.herkomst_id}</span> : null}</td>
                  <td>{r.patroon ?? "–"}{r.toewijzing_id ? <span className="text-muted"> (toew. #{r.toewijzing_id})</span> : ""}</td>
                  <td className="tnum">{r.periode ?? "–"}</td>
                  <td className="max-w-[180px] truncate">{r.kostenplaats}</td>
                  <td className="text-right tnum font-medium">{eur0(r.bedrag)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Drawer>
    </>
  );
}
