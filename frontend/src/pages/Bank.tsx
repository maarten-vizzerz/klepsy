import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { datumNL, eur0, Field, Fout, inputCls, OrgSelect, PageTitle } from "../components/form";
import { Badge, Button, Card, CardHeader, Empty } from "../components/ui";

interface Rekening { id: number; iban: string; naam: string; org_unit_id: number | null; account_id: number; kredietlimiet: number;
  minimum_saldo: number | null; is_spaarrekening: boolean; actief: boolean; laatste_saldo: { datum: string; saldo: number; bron: string } | null }

const LEEG = { iban: "", naam: "", org_unit_id: null as number | null, account_id: 0, kredietlimiet: "0", minimum_saldo: "", is_spaarrekening: false };

export default function Bank() {
  const qc = useQueryClient();
  const reks = useQuery<Rekening[]>({ queryKey: ["bank"], queryFn: () => api.get("/api/bank/rekeningen") });
  const schema = useQuery<{ rekeningen: { id: number; nummer: string; omschrijving: string; type: string; group_id: number | null }[];
    verdichtingen: { id: number; code: string }[] }>({ queryKey: ["rekeningschema"], queryFn: () => api.get("/api/rekeningschema") });
  const [f, setF] = useState(LEEG);
  const [saldo, setSaldo] = useState<Record<number, { datum: string; saldo: string }>>({});
  // liquide middelen (EFJ 1.7) eerst; zonder EFJ-indeling alle activarekeningen
  const liquide = new Set(schema.data?.verdichtingen.filter((g) => g.code === "1.7" || g.code?.startsWith("1.7.")).map((g) => g.id));
  const alleActiva = schema.data?.rekeningen.filter((r) => r.type === "ACTIVA") ?? [];
  const activa = alleActiva.some((r) => r.group_id && liquide.has(r.group_id)) ? alleActiva.filter((r) => r.group_id && liquide.has(r.group_id)) : alleActiva;
  const maak = useMutation({
    mutationFn: () => api.post("/api/bank/rekeningen", { ...f, account_id: f.account_id || activa[0]?.id, minimum_saldo: f.minimum_saldo || null }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["bank"] }); setF(LEEG); },
  });
  const zet = useMutation({
    mutationFn: (id: number) => api.post(`/api/bank/rekeningen/${id}/saldi`, saldo[id]),
    onSuccess: () => qc.invalidateQueries(),
  });

  return (
    <>
      <PageTitle title="Bankrekeningen" sub="Saldo handmatig, uit een bankafschrift (CAMT.053/CSV onder Bank & realisatie) of via de AFAS-koppeling." />
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {reks.data?.length === 0 && <Empty>Nog geen bankrekeningen.</Empty>}
          {reks.data?.map((r) => (
            <Card key={r.id}>
              <CardHeader title={r.naam} sub={r.iban.replace(/(.{4})/g, "$1 ").trim()}
                right={<div className="flex gap-1">{r.is_spaarrekening && <Badge>spaarrekening</Badge>}{!r.actief && <Badge tone="warn">inactief</Badge>}</div>} />
              <div className="grid gap-4 p-5 text-[13px] sm:grid-cols-3">
                <div><p className="text-muted">Laatste saldo</p><p className="font-display text-[20px] font-semibold tnum">{r.laatste_saldo ? `€ ${eur0(r.laatste_saldo.saldo)}` : "–"}</p>
                  <p className="text-[12px] text-muted">{r.laatste_saldo ? `${datumNL(r.laatste_saldo.datum)} · ${r.laatste_saldo.bron.toLowerCase()}` : "nog geen saldo"}</p></div>
                <div><p className="text-muted">Kredietlimiet</p><p className="tnum">€ {eur0(r.kredietlimiet)}</p>
                  <p className="mt-1 text-muted">Minimumsaldo</p><p className="tnum">{r.minimum_saldo === null ? "–" : `€ ${eur0(r.minimum_saldo)}`}</p></div>
                <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); zet.mutate(r.id); }}>
                  <p className="text-muted">Saldo vastleggen</p>
                  <input type="date" required className={inputCls} value={saldo[r.id]?.datum ?? ""} onChange={(e) => setSaldo({ ...saldo, [r.id]: { ...saldo[r.id], datum: e.target.value } })} />
                  <input required inputMode="decimal" placeholder="Saldo (bv. 250000.00)" className={inputCls} value={saldo[r.id]?.saldo ?? ""} onChange={(e) => setSaldo({ ...saldo, [r.id]: { ...saldo[r.id], saldo: e.target.value.replace(",", ".") } })} />
                  <Button size="sm" type="submit">Opslaan</Button>
                </form>
              </div>
            </Card>
          ))}
          <Fout error={zet.error} />
        </div>
        <Card>
          <CardHeader title="Nieuwe bankrekening" />
          <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); maak.mutate(); }}>
            <Field label="IBAN"><input className={inputCls} required value={f.iban} onChange={(e) => setF({ ...f, iban: e.target.value })} placeholder="NL.." /></Field>
            <Field label="Naam"><input className={inputCls} required value={f.naam} onChange={(e) => setF({ ...f, naam: e.target.value })} /></Field>
            <Field label="Eigenaar (org-eenheid)"><OrgSelect value={f.org_unit_id} onChange={(v) => setF({ ...f, org_unit_id: v })} leeg="Hele organisatie" /></Field>
            <Field label="Grootboekrekening liquide middelen">
              <select className={inputCls} value={f.account_id || activa[0]?.id || ""} onChange={(e) => setF({ ...f, account_id: Number(e.target.value) })}>
                {activa.map((a) => <option key={a.id} value={a.id}>{a.nummer} {a.omschrijving}</option>)}
              </select>
            </Field>
            <Field label="Kredietlimiet (€)"><input inputMode="decimal" className={inputCls} value={f.kredietlimiet} onChange={(e) => setF({ ...f, kredietlimiet: e.target.value.replace(",", ".") })} /></Field>
            <Field label="Minimumsaldo (€)" hint="Eigen signaalgrens; leeg = geen"><input inputMode="decimal" className={inputCls} value={f.minimum_saldo} onChange={(e) => setF({ ...f, minimum_saldo: e.target.value.replace(",", ".") })} /></Field>
            <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={f.is_spaarrekening} onChange={(e) => setF({ ...f, is_spaarrekening: e.target.checked })} /> Spaarrekening</label>
            <Fout error={maak.error} />
            <Button type="submit" disabled={!activa.length}>Toevoegen</Button>
          </form>
        </Card>
      </div>
    </>
  );
}
