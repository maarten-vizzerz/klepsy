import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { Fout, PageTitle, useOrgBoom } from "../components/form";
import { Button, Card, CardHeader } from "../components/ui";

function Upload({ titel, uitleg, pad, onKlaar }: { titel: string; uitleg: string; pad: string; onKlaar: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const m = useMutation({ mutationFn: () => api.upload(pad, file!), onSuccess: onKlaar });
  return (
    <Card>
      <CardHeader title={titel} sub={uitleg} />
      <div className="space-y-3 p-5">
        <input type="file" accept=".xlsx" className="text-[13px]" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <Button size="sm" disabled={!file || m.isPending} onClick={() => m.mutate()}>{m.isPending ? "Importeren…" : "Importeren"}</Button>
        <Fout error={m.error} />
        {m.data && <pre className="rounded-lg bg-plane p-3 text-[12px]">{JSON.stringify(m.data, null, 2)}</pre>}
      </div>
    </Card>
  );
}

export default function Stamdata() {
  const qc = useQueryClient();
  const boom = useOrgBoom();
  const schema = useQuery<{ schemas: { id: number; code: string; naam: string }[]; rekeningen: unknown[]; verdichtingen: unknown[] }>({
    queryKey: ["rekeningschema"], queryFn: () => api.get("/api/rekeningschema") });
  const klaar = () => qc.invalidateQueries();
  return (
    <>
      <PageTitle title="Stamdata" sub="Organisatieboom en rekeningschema, in hetzelfde Excel-formaat als Futuro." />
      <div className="mb-5 grid grid-cols-3 gap-4 text-[13px]">
        <Card className="px-5 py-4"><p className="text-muted">Org-eenheden</p><p className="font-display text-[22px] font-semibold">{boom.length}</p></Card>
        <Card className="px-5 py-4"><p className="text-muted">Rekeningschema's</p><p className="font-display text-[22px] font-semibold">{schema.data?.schemas.map((s) => s.code).join(", ") || "–"}</p></Card>
        <Card className="px-5 py-4"><p className="text-muted">Rekeningen / verdichtingen</p><p className="font-display text-[22px] font-semibold">{schema.data?.rekeningen.length ?? 0} / {schema.data?.verdichtingen.length ?? 0}</p></Card>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Upload titel="Rekeningschema (EFJ)" pad="/api/stamdata/rekeningschema" onKlaar={klaar}
          uitleg="'Rekeningschema met EFJ coderingen.xlsx'. Na import worden de standaardpatronen en kasstroomcategorieën op de EFJ-verdichtingen gezet." />
        <Upload titel="Organisatiestructuur" pad="/api/stamdata/organisatie" onKlaar={klaar}
          uitleg="'Organisatiestructuur.xlsx': Bestuur, Sector, Groep, BRIN, Sector2, Kostenplaats. Rode tekst = niet begrootbaar." />
      </div>
    </>
  );
}
