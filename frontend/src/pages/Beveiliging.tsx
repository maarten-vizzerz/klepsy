import { useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { Badge, Button, Card, CardHeader } from "../components/ui";

const input = "focusable mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-[14px]";

function Fout({ tekst }: { tekst: string }) {
  if (!tekst) return null;
  return <div className="rounded-lg border border-[#f3cccc] bg-[#fdeaea] px-3 py-2 text-[13px] text-[#b83232]">{tekst}</div>;
}

/** Wachtwoord wijzigen + tweestapsverificatie. `verplicht`: de gebruiker moet eerst een tijdelijk
 *  wachtwoord wijzigen en/of 2FA instellen; de pagina staat dan zonder zijbalk. */
export default function Beveiliging({ verplicht = false }: { verplicht?: boolean }) {
  const { user, logout } = useAuth();
  const stap = user?.moet_wachtwoord_wijzigen ? "wachtwoord" : user?.moet_2fa_instellen ? "2fa" : null;

  const inhoud = (
    <div className="mx-auto max-w-xl space-y-5">
      <div>
        <h1 className="text-[22px] font-semibold text-ink">{verplicht ? "Account beveiligen" : "Wachtwoord en tweestapsverificatie"}</h1>
        <p className="mt-0.5 text-[13.5px] text-muted">
          {stap === "wachtwoord"
            ? "Je bent ingelogd met een tijdelijk wachtwoord. Kies eerst een eigen wachtwoord."
            : stap === "2fa"
              ? "Voor jouw rol is tweestapsverificatie verplicht. Stel die in om verder te gaan."
              : "Beheer je wachtwoord en de tweestapsverificatie van je account."}
        </p>
      </div>
      {(!verplicht || stap === "wachtwoord") && <WachtwoordKaart />}
      {(!verplicht || stap === "2fa") && <TweeFactorKaart />}
      {verplicht && (
        <button onClick={logout} className="focusable text-[13px] text-muted hover:text-ink-soft">Uitloggen</button>
      )}
    </div>
  );

  if (!verplicht) return inhoud;
  return <div className="min-h-full bg-plane px-6 py-12">{inhoud}</div>;
}

function WachtwoordKaart() {
  const { user, setUser } = useAuth();
  const [huidig, setHuidig] = useState("");
  const [nieuw, setNieuw] = useState("");
  const [herhaal, setHerhaal] = useState("");
  const [fout, setFout] = useState("");
  const [klaar, setKlaar] = useState(false);
  const [bezig, setBezig] = useState(false);

  const opslaan = async (e: React.FormEvent) => {
    e.preventDefault();
    setFout("");
    if (nieuw !== herhaal) return setFout("De twee nieuwe wachtwoorden zijn niet gelijk");
    setBezig(true);
    try {
      const me = await api.post("/api/auth/wachtwoord", { huidig, nieuw });
      setHuidig(""); setNieuw(""); setHerhaal(""); setKlaar(true);
      setUser(me);
    } catch (err: any) {
      setFout(err.message);
    } finally {
      setBezig(false);
    }
  };

  return (
    <Card>
      <CardHeader title="Wachtwoord" sub={user?.moet_wachtwoord_wijzigen ? "Tijdelijk wachtwoord: wijzigen verplicht" : "Minimaal 12 tekens. Andere sessies worden daarna beëindigd."} />
      <form onSubmit={opslaan} className="space-y-3 px-5 pb-5 pt-4">
        <Fout tekst={fout} />
        {klaar && <p className="text-[13px] text-[#0a7a0a]">✓ Wachtwoord gewijzigd.</p>}
        <label className="block">
          <span className="text-[12.5px] font-medium text-ink-soft">{user?.moet_wachtwoord_wijzigen ? "Tijdelijk wachtwoord" : "Huidig wachtwoord"}</span>
          <input type="password" autoComplete="current-password" className={input} value={huidig} onChange={(e) => setHuidig(e.target.value)} required />
        </label>
        <label className="block">
          <span className="text-[12.5px] font-medium text-ink-soft">Nieuw wachtwoord</span>
          <input type="password" autoComplete="new-password" minLength={12} className={input} value={nieuw} onChange={(e) => setNieuw(e.target.value)} required />
        </label>
        <label className="block">
          <span className="text-[12.5px] font-medium text-ink-soft">Nieuw wachtwoord herhalen</span>
          <input type="password" autoComplete="new-password" minLength={12} className={input} value={herhaal} onChange={(e) => setHerhaal(e.target.value)} required />
        </label>
        <Button type="submit" disabled={bezig}>{bezig ? "Opslaan…" : "Wachtwoord wijzigen"}</Button>
      </form>
    </Card>
  );
}

function Herstelcodes({ codes }: { codes: string[] }) {
  const [gekopieerd, setGekopieerd] = useState(false);
  return (
    <div>
      <p className="text-[13.5px] text-ink-soft">
        Bewaar deze herstelcodes op een veilige plek, bijvoorbeeld in je wachtwoordkluis. Elke code werkt één keer,
        als je je telefoon niet bij de hand hebt. Ze worden <strong>niet</strong> opnieuw getoond.
      </p>
      <div className="mt-3 grid grid-cols-2 gap-2 rounded-lg border border-line bg-plane p-3 font-mono text-[13px] tnum">
        {codes.map((c) => <span key={c}>{c}</span>)}
      </div>
      <Button variant="outline" size="sm" className="mt-2" onClick={async () => {
        try { await navigator.clipboard.writeText(codes.join("\n")); setGekopieerd(true); } catch { /* geen klembord */ }
      }}>{gekopieerd ? "✓ Gekopieerd" : "Kopiëren"}</Button>
    </div>
  );
}

function TweeFactorKaart() {
  const { user, setUser } = useAuth();
  const [setup, setSetup] = useState<any>(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [fout, setFout] = useState("");
  const [vernieuwCode, setVernieuwCode] = useState("");
  const [pending, setPending] = useState<any>(null);

  const start = async () => {
    setFout("");
    try { setSetup(await api.post("/api/auth/2fa/setup")); } catch (e: any) { setFout(e.message); }
  };
  const activeer = async () => {
    setFout("");
    try {
      const r = await api.post("/api/auth/2fa/enable", { code });
      setCodes(r.recovery_codes);
      setPending(r.user);          // pas na 'Ik heb ze bewaard' doorgaan (anders verdwijnt de verplichte pagina)
    } catch (e: any) {
      setFout(e.message);
    }
  };
  const vernieuw = async () => {
    setFout("");
    try { setCodes((await api.post("/api/auth/2fa/herstelcodes", { code: vernieuwCode })).recovery_codes); setVernieuwCode(""); }
    catch (e: any) { setFout(e.message); }
  };
  const uitzetten = async () => {
    const pw = prompt("Bevestig met je wachtwoord om tweestapsverificatie uit te zetten:");
    if (!pw) return;
    try { setUser((await api.post("/api/auth/2fa/disable", { password: pw })).user); setSetup(null); setCodes(null); }
    catch (e: any) { setFout(e.message); }
  };

  return (
    <Card>
      <CardHeader
        title="Tweestapsverificatie"
        sub="Met een authenticator-app (bijv. Microsoft Authenticator, Google Authenticator of 1Password)."
        right={user?.totp_enabled ? <Badge tone="good">Actief</Badge> : user?.twee_factor_verplicht ? <Badge tone="warn">Verplicht</Badge> : <Badge>Uit</Badge>}
      />
      <div className="space-y-4 px-5 pb-5 pt-4">
        <Fout tekst={fout} />
        {codes ? (
          <>
            <Herstelcodes codes={codes} />
            {pending && <Button onClick={() => { setUser(pending); setPending(null); setCodes(null); }}>Ik heb de codes bewaard, verder</Button>}
            {!pending && <Button variant="outline" onClick={() => setCodes(null)}>Sluiten</Button>}
          </>
        ) : user?.totp_enabled ? (
          <>
            <p className="text-[13.5px] text-ink-soft">Tweestapsverificatie is actief. Bij het inloggen vragen we om een code uit je app of een herstelcode.</p>
            <div>
              <p className="text-[12.5px] font-medium text-ink-soft">Nieuwe herstelcodes (de oude vervallen)</p>
              <div className="mt-1 flex gap-2">
                <input value={vernieuwCode} onChange={(e) => setVernieuwCode(e.target.value)} maxLength={6} inputMode="numeric" placeholder="code uit de app" className="focusable w-44 rounded-lg border border-line px-3 py-2 text-[14px] tnum" />
                <Button variant="outline" onClick={vernieuw} disabled={vernieuwCode.length < 6}>Nieuwe codes</Button>
              </div>
            </div>
            {!user.twee_factor_verplicht && <Button variant="danger" onClick={uitzetten}>Uitzetten</Button>}
            {user.twee_factor_verplicht && <p className="text-[12.5px] text-muted">Voor jouw rol kan tweestapsverificatie niet uit. Nieuwe telefoon én herstelcodes kwijt? Vraag de beheerder om een reset.</p>}
          </>
        ) : !setup ? (
          <Button onClick={start}>Tweestapsverificatie instellen</Button>
        ) : (
          <>
            <p className="text-[13.5px] text-ink-soft">1. Scan de QR-code met je authenticator-app:</p>
            <img src={setup.qr} alt="QR-code voor de authenticator-app" className="h-44 w-44 rounded-lg border border-line bg-white p-2" />
            <p className="text-[12px] text-muted">Of voer de sleutel handmatig in: <span className="break-all font-mono tnum">{setup.secret}</span></p>
            <p className="text-[13.5px] text-ink-soft">2. Voer de 6-cijferige code uit de app in:</p>
            <div className="flex gap-2">
              <input autoFocus value={code} onChange={(e) => setCode(e.target.value)} maxLength={6} inputMode="numeric" autoComplete="one-time-code" placeholder="000000" className="focusable w-40 rounded-lg border border-line px-3 py-2 text-center text-[18px] tracking-[0.3em] tnum" />
              <Button onClick={activeer} disabled={code.length < 6}>Activeren</Button>
            </div>
          </>
        )}
      </div>
    </Card>
  );
}
