import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { ROLE_LABEL, useAuth } from "../auth";
import { Field, Fout, OrgSelect, PageTitle, datumNL, inputCls, useOrgBoom } from "../components/form";
import { Badge, Button, Card, Drawer, Empty, Spinner } from "../components/ui";

interface Scope { org_unit_id: number | null; account_group_id: number | null; can_write: boolean }
interface Gebruiker {
  id: number; naam: string; email: string; role: string; is_active: boolean; totp_enabled: boolean;
  moet_2fa_instellen: boolean; twee_factor_verplicht: boolean; herstelcodes_over: number | null;
  moet_wachtwoord_wijzigen: boolean; last_login_at: string | null; gedeactiveerd_op: string | null; scopes: Scope[];
}
interface Verdichting { id: number; parent_id: number | null; code: string; naam: string; level: string }

const ROLLEN = ["CONTROLLER", "BESTUURDER", "DIRECTEUR", "HR", "ADMINISTRATEUR", "TOEZICHTHOUDER", "BEHEERDER"];
const ROL_UITLEG: Record<string, string> = {
  CONTROLLER: "Alles inrichten en berekenen. 2FA verplicht.",
  BESTUURDER: "Ziet alles; kan prognoses definitief maken.",
  DIRECTEUR: "Eigen school of eenheid (via de scope).",
  HR: "Personele kant, binnen de scope.",
  ADMINISTRATEUR: "Inrichten en importeren.",
  TOEZICHTHOUDER: "Alleen lezen.",
  BEHEERDER: "Gebruikers en rechten beheren; mag alles. 2FA verplicht.",
};
const leeg = { naam: "", email: "", role: "CONTROLLER", scopes: [] as Scope[] };

export default function Gebruikers() {
  const qc = useQueryClient();
  const { user } = useAuth();
  const lijst = useQuery<Gebruiker[]>({ queryKey: ["gebruikers"], queryFn: () => api.get("/api/gebruikers") });
  const [bewerk, setBewerk] = useState<Gebruiker | "nieuw" | null>(null);
  const [wachtwoord, setWachtwoord] = useState<{ naam: string; email: string; wachtwoord: string } | null>(null);
  const [toonInactief, setToonInactief] = useState(false);

  const gebruikers = (lijst.data ?? []).filter((g) => toonInactief || g.is_active);
  const inactief = (lijst.data ?? []).filter((g) => !g.is_active).length;

  return (
    <div>
      <PageTitle
        title="Gebruikers"
        sub="Accounts, rollen en rechten. Gebruikers worden gedeactiveerd, niet verwijderd: de audittrail blijft kloppen."
        right={<Button onClick={() => setBewerk("nieuw")}>+ Nieuwe gebruiker</Button>}
      />
      <Fout error={lijst.error} />
      {lijst.isLoading ? <Spinner /> : gebruikers.length === 0 ? <Empty>Nog geen gebruikers.</Empty> : (
        <Card className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-line text-left text-[11.5px] uppercase tracking-wide text-muted">
                <th className="px-4 py-2.5 font-medium">Naam</th>
                <th className="px-4 py-2.5 font-medium">Rol</th>
                <th className="px-4 py-2.5 font-medium">Scope</th>
                <th className="px-4 py-2.5 font-medium">2FA</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 font-medium">Laatst ingelogd</th>
              </tr>
            </thead>
            <tbody>
              {gebruikers.map((g) => (
                <tr key={g.id} onClick={() => setBewerk(g)} className={`cursor-pointer border-b border-line last:border-0 hover:bg-plane ${g.is_active ? "" : "opacity-55"}`}>
                  <td className="px-4 py-2.5">
                    <div className="font-medium text-ink">{g.naam}{g.id === user?.id && <span className="ml-1.5 text-[11.5px] font-normal text-muted">(jij)</span>}</div>
                    <div className="text-[12px] text-muted">{g.email}</div>
                  </td>
                  <td className="px-4 py-2.5">{ROLE_LABEL[g.role] ?? g.role}</td>
                  <td className="px-4 py-2.5 text-ink-soft">{g.scopes.length === 0 ? <span className="text-muted">geen beperking</span> : `${g.scopes.length} ${g.scopes.length === 1 ? "regel" : "regels"}`}</td>
                  <td className="px-4 py-2.5">
                    {g.totp_enabled ? <Badge tone="good">Actief</Badge> : g.twee_factor_verplicht ? <Badge tone="warn">Nog instellen</Badge> : <Badge>Uit</Badge>}
                  </td>
                  <td className="px-4 py-2.5">
                    {!g.is_active ? <Badge tone="bad">Gedeactiveerd</Badge> : g.moet_wachtwoord_wijzigen ? <Badge tone="info">Tijdelijk wachtwoord</Badge> : <Badge tone="good">Actief</Badge>}
                  </td>
                  <td className="px-4 py-2.5 text-ink-soft">{g.last_login_at ? datumNL(g.last_login_at) : <span className="text-muted">nooit</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {inactief > 0 && (
        <label className="mt-3 flex items-center gap-2 text-[13px] text-ink-soft">
          <input type="checkbox" checked={toonInactief} onChange={(e) => setToonInactief(e.target.checked)} />
          Gedeactiveerde gebruikers tonen ({inactief})
        </label>
      )}

      <Drawer open={bewerk !== null} onClose={() => setBewerk(null)} title={bewerk === "nieuw" ? "Nieuwe gebruiker" : "Gebruiker"} width="max-w-xl">
        {bewerk !== null && (
          <GebruikerForm
            key={bewerk === "nieuw" ? "nieuw" : bewerk.id}
            gebruiker={bewerk === "nieuw" ? null : bewerk}
            eigen={bewerk !== "nieuw" && bewerk.id === user?.id}
            onKlaar={(g, ww) => {
              qc.invalidateQueries({ queryKey: ["gebruikers"] });
              if (ww) setWachtwoord({ naam: g.naam, email: g.email, wachtwoord: ww });
              setBewerk(ww ? null : g);
            }}
            onSluit={() => setBewerk(null)}
          />
        )}
      </Drawer>

      <Drawer open={wachtwoord !== null} onClose={() => setWachtwoord(null)} title="Tijdelijk wachtwoord">
        {wachtwoord && <TijdelijkWachtwoord {...wachtwoord} />}
      </Drawer>
    </div>
  );
}

function TijdelijkWachtwoord({ naam, email, wachtwoord }: { naam: string; email: string; wachtwoord: string }) {
  const [gekopieerd, setGekopieerd] = useState(false);
  return (
    <div className="space-y-4 text-[13.5px] text-ink-soft">
      <p>Geef dit tijdelijke wachtwoord zelf door aan <strong className="text-ink">{naam}</strong> ({email}), bij voorkeur via een
        ander kanaal dan het e-mailadres, bijvoorbeeld telefonisch of via een wachtwoordkluis.</p>
      <div className="rounded-lg border border-line bg-plane px-4 py-3 text-center font-mono text-[20px] tracking-wide text-ink tnum">{wachtwoord}</div>
      <Button variant="outline" onClick={async () => { try { await navigator.clipboard.writeText(wachtwoord); setGekopieerd(true); } catch { /* geen klembord */ } }}>
        {gekopieerd ? "✓ Gekopieerd" : "Kopiëren"}
      </Button>
      <p className="text-[12.5px] text-muted">Dit wachtwoord wordt maar één keer getoond en nergens bewaard. Bij de eerste keer
        inloggen moet de gebruiker een eigen wachtwoord kiezen; controller en beheerder stellen daarna ook
        tweestapsverificatie in. Mailen kan pas als er een mailprovider is gekoppeld.</p>
    </div>
  );
}

function GebruikerForm({ gebruiker, eigen, onKlaar, onSluit }: {
  gebruiker: Gebruiker | null; eigen: boolean; onKlaar: (g: Gebruiker, wachtwoord?: string) => void; onSluit: () => void;
}) {
  const [form, setForm] = useState(gebruiker ? { naam: gebruiker.naam, email: gebruiker.email, role: gebruiker.role, scopes: gebruiker.scopes } : leeg);
  const schema = useQuery<{ verdichtingen: Verdichting[] }>({ queryKey: ["rekeningschema"], queryFn: () => api.get("/api/rekeningschema") });
  const boom = useOrgBoom();
  const orgNaam = (id: number | null) => { const u = boom.find((b) => b.unit.id === id)?.unit; return u ? `${u.code ? u.code + " " : ""}${u.naam}` : "?"; };
  const verdichtingen = schema.data?.verdichtingen ?? [];

  const opslaan = useMutation({
    mutationFn: () => gebruiker ? api.put(`/api/gebruikers/${gebruiker.id}`, form) : api.post("/api/gebruikers", form),
    onSuccess: (r: any) => (gebruiker ? onKlaar(r) : onKlaar(r.gebruiker, r.tijdelijk_wachtwoord)),
  });
  const actie = useMutation({
    mutationFn: (pad: string) => api.post(`/api/gebruikers/${gebruiker!.id}/${pad}`),
    onSuccess: (r: any) => (r.tijdelijk_wachtwoord ? onKlaar(r.gebruiker, r.tijdelijk_wachtwoord) : onKlaar(r)),
  });
  const bevestig = (tekst: string, pad: string) => { if (confirm(tekst)) actie.mutate(pad); };

  const zet = (i: number, s: Partial<Scope>) => setForm({ ...form, scopes: form.scopes.map((x, j) => (j === i ? { ...x, ...s } : x)) });
  const scopeTelt = !["BESTUURDER", "BEHEERDER", "ADMINISTRATEUR", "CONTROLLER", "TOEZICHTHOUDER"].includes(form.role);

  return (
    <div className="space-y-5">
      <Fout error={opslaan.error || actie.error} />
      <div className="space-y-3">
        <Field label="Naam"><input className={inputCls} value={form.naam} onChange={(e) => setForm({ ...form, naam: e.target.value })} /></Field>
        <Field label="E-mailadres (inlognaam)"><input type="email" className={inputCls} value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="Rol" hint={ROL_UITLEG[form.role]}>
          <select className={inputCls} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} disabled={eigen}>
            {ROLLEN.map((r) => <option key={r} value={r}>{ROLE_LABEL[r] ?? r}</option>)}
          </select>
        </Field>
      </div>

      <div>
        <div className="flex items-center justify-between">
          <h4 className="text-[13px] font-semibold text-ink">Scope</h4>
          <div className="flex gap-1.5">
            <Button size="sm" variant="outline" onClick={() => setForm({ ...form, scopes: [...form.scopes, { org_unit_id: boom[0]?.unit.id ?? null, account_group_id: null, can_write: false }] })}>+ Org-eenheid</Button>
            <Button size="sm" variant="outline" onClick={() => setForm({ ...form, scopes: [...form.scopes, { org_unit_id: null, account_group_id: verdichtingen[0]?.id ?? null, can_write: false }] })} disabled={!verdichtingen.length}>+ Rekeningschema-tak</Button>
          </div>
        </div>
        <p className="mt-1 text-[12px] text-muted">
          {scopeTelt
            ? "Een org-eenheid geldt voor de eenheid en alles eronder. Zonder scope bepaalt de rol wat iemand ziet."
            : "Voor deze rol geldt geen beperking: de scope wordt bewaard maar telt niet mee."}
        </p>
        <div className="mt-2 space-y-2">
          {form.scopes.map((s, i) => (
            <div key={i} className="flex items-center gap-2 rounded-lg border border-line p-2">
              <div className="min-w-0 flex-1">
                {s.org_unit_id !== null ? (
                  <OrgSelect value={s.org_unit_id} onChange={(v) => v && zet(i, { org_unit_id: v })} leeg="Kies een eenheid" />
                ) : (
                  <select className={inputCls} value={s.account_group_id ?? ""} onChange={(e) => zet(i, { account_group_id: Number(e.target.value) })}>
                    {verdichtingen.map((v) => <option key={v.id} value={v.id}>{v.code} {v.naam}</option>)}
                  </select>
                )}
              </div>
              <select className="focusable rounded-lg border border-line bg-surface px-2 py-1.5 text-[13px]" value={s.can_write ? "1" : "0"} onChange={(e) => zet(i, { can_write: e.target.value === "1" })}>
                <option value="0">Lezen</option>
                <option value="1">Schrijven</option>
              </select>
              <button className="focusable rounded-md px-2 py-1 text-muted hover:bg-plane" aria-label="Scope verwijderen" onClick={() => setForm({ ...form, scopes: form.scopes.filter((_, j) => j !== i) })}>✕</button>
            </div>
          ))}
          {form.scopes.length === 0 && <p className="text-[12.5px] text-muted">Geen scope: geen beperking.</p>}
        </div>
        {gebruiker && form.scopes.some((s) => s.org_unit_id) && <p className="mt-1 text-[11.5px] text-muted">Nu: {form.scopes.filter((s) => s.org_unit_id).map((s) => orgNaam(s.org_unit_id)).join(", ")}</p>}
      </div>

      <div className="flex gap-2">
        <Button onClick={() => opslaan.mutate()} disabled={opslaan.isPending || !form.naam || !form.email}>
          {gebruiker ? "Opslaan" : "Aanmaken en tijdelijk wachtwoord tonen"}
        </Button>
        <Button variant="ghost" onClick={onSluit}>Annuleren</Button>
      </div>

      {gebruiker && (
        <div className="space-y-3 border-t border-line pt-4">
          <h4 className="text-[13px] font-semibold text-ink">Beveiliging</h4>
          <dl className="grid grid-cols-2 gap-y-1 text-[12.5px]">
            <dt className="text-muted">Tweestapsverificatie</dt>
            <dd>{gebruiker.totp_enabled ? `actief (${gebruiker.herstelcodes_over} herstelcodes over)` : gebruiker.twee_factor_verplicht ? "verplicht, nog niet ingesteld" : "uit"}</dd>
            <dt className="text-muted">Wachtwoord</dt>
            <dd>{gebruiker.moet_wachtwoord_wijzigen ? "tijdelijk (nog wijzigen)" : "eigen wachtwoord"}</dd>
            <dt className="text-muted">Laatst ingelogd</dt>
            <dd>{gebruiker.last_login_at ? datumNL(gebruiker.last_login_at) : "nooit"}</dd>
            {gebruiker.gedeactiveerd_op && (<><dt className="text-muted">Gedeactiveerd op</dt><dd>{datumNL(gebruiker.gedeactiveerd_op)}</dd></>)}
          </dl>
          <div className="flex flex-wrap gap-2">
            {!eigen && gebruiker.is_active && (
              <Button size="sm" variant="outline" onClick={() => bevestig(`Nieuw tijdelijk wachtwoord voor ${gebruiker.naam}? Het huidige wachtwoord vervalt en lopende sessies worden beëindigd.`, "wachtwoord-reset")}>Wachtwoord resetten</Button>
            )}
            {gebruiker.totp_enabled && (
              <Button size="sm" variant="outline" onClick={() => bevestig(`Tweestapsverificatie van ${gebruiker.naam} loskoppelen? Alleen doen als telefoon én herstelcodes kwijt zijn.${gebruiker.twee_factor_verplicht ? " Bij de volgende keer inloggen moet 2FA opnieuw worden ingesteld." : ""}${eigen ? " Je wordt zelf uitgelogd." : ""}`, "2fa-reset")}>2FA resetten</Button>
            )}
            {!eigen && gebruiker.is_active && (
              <Button size="sm" variant="danger" onClick={() => bevestig(`${gebruiker.naam} deactiveren? Inloggen kan dan niet meer; lopende sessies worden beëindigd. De gebruiker blijft bewaard voor de audittrail.`, "deactiveer")}>Deactiveren</Button>
            )}
            {!gebruiker.is_active && <Button size="sm" onClick={() => actie.mutate("activeer")}>Weer activeren</Button>}
          </div>
        </div>
      )}
    </div>
  );
}
