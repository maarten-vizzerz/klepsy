import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { useAuth } from "../auth";
import { datumNL, Field, Fout, inputCls, PageTitle } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty } from "../components/ui";
import { usePrognose } from "../prognose";

export default function Prognoses() {
  const qc = useQueryClient();
  const { user } = useAuth();
  const { prognoses, kies } = usePrognose();
  const versies = useQuery<{ id: number; naam: string; basisjaar: number }[]>({ queryKey: ["begrotingen"], queryFn: () => api.get("/api/begrotingen") });
  const [form, setForm] = useState({ naam: "", budget_version_id: 0, peildatum: new Date().toISOString().slice(0, 10), horizon_maanden: 18 });
  const vernieuw = () => qc.invalidateQueries();
  const maak = useMutation({ mutationFn: () => api.post("/api/prognoses", { ...form, budget_version_id: form.budget_version_id || versies.data?.[0]?.id }),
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
                <thead className="text-left text-muted"><tr><th className="py-1.5 font-medium">Naam</th><th className="font-medium">Peildatum</th>
                  <th className="font-medium">Horizon</th><th className="font-medium">Status</th><th className="text-right font-medium">Regels</th><th /></tr></thead>
                <tbody>
                  {prognoses.map((p) => (
                    <tr key={p.id} className="border-t border-line">
                      <td className="py-2">{p.naam}{p.meldingen ? <span className="ml-2"><Badge tone="warn">{p.meldingen} meldingen</Badge></span> : null}</td>
                      <td>{datumNL(p.peildatum)}</td><td>{p.horizon_maanden} mnd</td>
                      <td><Badge tone={p.status === "DEFINITIEF" ? "good" : "neutral"}>{p.status.toLowerCase()}</Badge></td>
                      <td className="text-right tnum">{p.regels}</td>
                      <td className="space-x-1 whitespace-nowrap text-right">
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
              <Field label="Peildatum" hint="Beginsaldo op deze datum; kasstromen daarna."><input type="date" className={inputCls} value={form.peildatum} onChange={(e) => setForm({ ...form, peildatum: e.target.value })} /></Field>
              <Field label="Horizon (maanden)"><input type="number" min={1} max={120} className={inputCls} value={form.horizon_maanden} onChange={(e) => setForm({ ...form, horizon_maanden: Number(e.target.value) })} /></Field>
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
