import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { useAuth } from "../auth";
import { datumNL, eur0, Field, Fout, inputCls, PageTitle } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty } from "../components/ui";
import { usePrognose } from "../prognose";

export default function Prognoses() {
  const qc = useQueryClient();
  const { user } = useAuth();
  const { prognoses, kies } = usePrognose();
  const versies = useQuery<{ id: number; naam: string; basisjaar: number }[]>({ queryKey: ["begrotingen"], queryFn: () => api.get("/api/begrotingen") });
  const [form, setForm] = useState({ naam: "", budget_version_id: 0, peildatum: new Date().toISOString().slice(0, 10), horizon_maanden: 18,
    weken_detail: 13, inhaal: false, vervallen_open_post_dagen: 14, scenario_id: "" as string | number });
  const scenarios = useQuery<{ id: number; naam: string }[]>({ queryKey: ["scenarios"], queryFn: () => api.get("/api/scenarios") });
  const vernieuw = () => qc.invalidateQueries();
  const maak = useMutation({ mutationFn: () => api.post("/api/prognoses", { ...form, budget_version_id: form.budget_version_id || versies.data?.[0]?.id,
    scenario_id: form.scenario_id ? Number(form.scenario_id) : null }),
    onSuccess: (p: any) => { kies(p.id); vernieuw(); setForm({ ...form, naam: "" }); } });
  const actie = useMutation({ mutationFn: ({ id, wat }: { id: number; wat: string }) =>
    wat === "verwijder" ? api.del(`/api/prognoses/${id}`) : api.post(`/api/prognoses/${id}/${wat}`), onSuccess: vernieuw });
  const magInrichten = ["CONTROLLER", "BEHEERDER", "ADMINISTRATEUR"].includes(user!.role);
  const magDefinitief = ["CONTROLLER", "BEHEERDER", "BESTUURDER"].includes(user!.role);

  return (
    <>
      <PageTitle title="Prognoses" sub="Een prognose rekent een begroting met patronen door tot kasstromen, vanaf de peildatum." />
      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="Prognoses" />
          <div className="p-5">
            {prognoses.length === 0 ? <Empty>Nog geen prognoses.</Empty> : (
              <table className="w-full text-[13px]">
                <thead className="text-left text-muted"><tr><th className="py-1.5 pr-3 font-medium">Naam</th><th className="pr-3 font-medium">Peildatum</th>
                  <th className="pr-3 font-medium">Horizon</th><th className="pr-3 font-medium">Status</th><th className="pr-3 text-right font-medium">Regels</th><th /></tr></thead>
                <tbody>
                  {prognoses.map((p) => (
                    <tr key={p.id} className="border-t border-line">
                      <td className="py-2 pr-3">{p.naam}{p.meldingen ? <span className="ml-2"><Badge tone="warn">{p.meldingen} meldingen</Badge></span> : null}
                        {p.netting && <div className="mt-0.5 text-[11.5px] text-muted">
                          opgemaakt: {Object.entries(p.netting.opgemaakt).map(([k, v]) => `${k.toLowerCase().replace("_", " ")} € ${eur0(v)}`).join(" · ") || "–"}
                          {" · "}{p.netting.open_posten} open posten · {p.netting.verplichtingstermijnen} contracttermijnen
                          {p.netting.vervallen ? ` · vervallen € ${eur0(p.netting.vervallen)}` : ""}{p.netting.ingehaald ? ` · ingehaald € ${eur0(p.netting.ingehaald)}` : ""}
                        </div>}</td>
                      <td className="whitespace-nowrap pr-3">{datumNL(p.peildatum)}</td><td className="whitespace-nowrap pr-3">{p.horizon_maanden} mnd</td>
                      <td className="pr-3"><Badge tone={p.status === "DEFINITIEF" ? "good" : "neutral"}>{p.status.toLowerCase()}</Badge></td>
                      <td className="pr-3 text-right tnum">{p.regels}</td>
                      <td className="space-x-1 whitespace-nowrap text-right">
                        <a href={`/api/prognoses/${p.id}/export.xlsx`} className="focusable inline-flex rounded-lg px-2.5 py-1.5 text-[13px] text-ink-soft hover:bg-plane">Excel ↓</a>
                        {p.status === "CONCEPT" && magInrichten && <Button size="sm" variant="outline" onClick={() => actie.mutate({ id: p.id, wat: "bereken" })}>Herbereken</Button>}
                        {p.status === "CONCEPT" && magDefinitief && <Button size="sm" variant="outline" onClick={() => confirmEn(`"${p.naam}" definitief maken? De prognose wordt bevroren.`, () => actie.mutate({ id: p.id, wat: "definitief" }))}>Definitief</Button>}
                        {p.status === "CONCEPT" && magInrichten && <Button size="sm" variant="ghost" onClick={() => confirmEn(`"${p.naam}" verwijderen?`, () => actie.mutate({ id: p.id, wat: "verwijder" }))}>✕</Button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="mt-3"><Fout error={actie.error} /></div>
          </div>
        </Card>
        {magInrichten && (
          <Card>
            <CardHeader title="Nieuwe prognose" />
            <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
              <Field label="Naam"><input className={inputCls} required value={form.naam} onChange={(e) => setForm({ ...form, naam: e.target.value })} placeholder="Prognose december 2026" /></Field>
              <Field label="Begroting">
                <select className={inputCls} value={form.budget_version_id || versies.data?.[0]?.id || ""} onChange={(e) => setForm({ ...form, budget_version_id: Number(e.target.value) })}>
                  {versies.data?.map((v) => <option key={v.id} value={v.id}>{v.naam}</option>)}
                </select>
              </Field>
              <Field label="Scenario"><select className={inputCls} value={form.scenario_id} onChange={(e) => setForm({ ...form, scenario_id: e.target.value })}>
                <option value="">Geen (basis)</option>{scenarios.data?.map((s) => <option key={s.id} value={s.id}>{s.naam}</option>)}</select></Field>
              <Field label="Peildatum" hint="Beginsaldo op deze datum; kasstromen daarna."><input type="date" className={inputCls} value={form.peildatum} onChange={(e) => setForm({ ...form, peildatum: e.target.value })} /></Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Horizon (maanden)"><input type="number" min={1} max={120} className={inputCls} value={form.horizon_maanden} onChange={(e) => setForm({ ...form, horizon_maanden: Number(e.target.value) })} /></Field>
                <Field label="Weken detail"><input type="number" min={0} max={26} className={inputCls} value={form.weken_detail} onChange={(e) => setForm({ ...form, weken_detail: Number(e.target.value) })} /></Field>
              </div>
              <Field label="Vervallen open posten na (dagen)" hint="Een vervallen post wordt verwacht op peildatum + n dagen"><input type="number" min={0} className={inputCls} value={form.vervallen_open_post_dagen} onChange={(e) => setForm({ ...form, vervallen_open_post_dagen: Number(e.target.value) })} /></Field>
              <label className="flex items-start gap-2 text-[13px]"><input type="checkbox" className="mt-0.5" checked={form.inhaal} onChange={(e) => setForm({ ...form, inhaal: e.target.checked })} />
                <span>Inhaal: niet-gerealiseerde begroting van vóór de peildatum doorschuiven <span className="block text-[11.5px] text-muted">Anders vervalt die.</span></span></label>
              <Fout error={maak.error} />
              <Button type="submit" disabled={maak.isPending || !versies.data?.length}>{maak.isPending ? "Berekenen…" : "Maken en berekenen"}</Button>
            </form>
          </Card>
        )}
      </div>
    </>
  );
}

/** Bevestiging zonder blokkerende browserdialoog zou mooier zijn; voor nu de native confirm. */
export function confirmEn(vraag: string, doe: () => void) {
  if (window.confirm(vraag)) doe();
}
