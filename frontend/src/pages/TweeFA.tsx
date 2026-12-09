import { useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { Button, Card } from "../components/ui";

export default function TweeFA() {
  const { user, refresh } = useAuth();
  const [setup, setSetup] = useState<any>(null);
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const [error, setError] = useState("");

  const start = async () => {
    setError("");
    setSetup(await api.post("/api/auth/2fa/setup"));
  };
  const enable = async () => {
    setError("");
    try {
      const r = await api.post("/api/auth/2fa/enable", { code });
      setRecovery(r.recovery_codes);
      await refresh();
    } catch (e: any) {
      setError(e.message);
    }
  };
  const disable = async () => {
    const pw = prompt("Bevestig met je wachtwoord om 2FA uit te schakelen:");
    if (!pw) return;
    try {
      await api.post("/api/auth/2fa/disable", { password: pw });
      await refresh();
      setSetup(null);
      setRecovery(null);
    } catch (e: any) {
      setError(e.message);
    }
  };

  return (
    <div className="mx-auto max-w-xl space-y-5">
      <div>
        <h1 className="text-[22px] font-semibold text-ink">Tweestapsverificatie</h1>
        <p className="mt-0.5 text-[13.5px] text-muted">TOTP-2FA met een authenticator-app (Google Authenticator, 1Password, …).</p>
      </div>

      {error && <div className="rounded-lg border border-[#f3cccc] bg-[#fdeaea] px-3 py-2 text-[13px] text-[#b83232]">{error}</div>}

      <Card className="p-6">
        {user?.totp_enabled ? (
          <div>
            <p className="text-[14px] font-medium text-[#0a7a0a]">✓ 2FA is actief voor je account.</p>
            <Button variant="danger" className="mt-4" onClick={disable}>2FA uitschakelen</Button>
          </div>
        ) : !setup ? (
          <div>
            <p className="text-[14px] text-ink-soft">2FA is nog niet ingeschakeld.</p>
            <Button className="mt-3" onClick={start}>2FA instellen</Button>
          </div>
        ) : recovery ? (
          <div>
            <p className="text-[14px] font-medium text-[#0a7a0a]">✓ 2FA ingeschakeld! Bewaar je herstelcodes veilig:</p>
            <div className="mt-3 grid grid-cols-2 gap-2 rounded-lg border border-line bg-plane p-3 font-mono text-[13px] tnum">
              {recovery.map((c) => <span key={c}>{c}</span>)}
            </div>
          </div>
        ) : (
          <div>
            <p className="text-[14px] text-ink-soft">1. Scan de QR-code met je authenticator-app:</p>
            <img src={setup.qr} alt="QR-code" className="mt-3 h-44 w-44 rounded-lg border border-line bg-white p-2" />
            <p className="mt-2 text-[12px] text-muted">Of voer handmatig in: <span className="font-mono tnum">{setup.secret}</span></p>
            <p className="mt-4 text-[14px] text-ink-soft">2. Voer de 6-cijferige code in:</p>
            <div className="mt-2 flex gap-2">
              <input value={code} onChange={(e) => setCode(e.target.value)} maxLength={6} inputMode="numeric" placeholder="000000" className="focusable w-40 rounded-lg border border-line px-3 py-2 text-center text-[18px] tracking-[0.3em] tnum" />
              <Button onClick={enable} disabled={code.length < 6}>Inschakelen</Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
