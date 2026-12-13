import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { Button } from "../components/ui";

// Alleen lokaal (frontend/.env.development): demo-accounts tonen en vooraf invullen.
const TOON_DEMO = import.meta.env.VITE_TOON_DEMO_ACCOUNTS === "true";

const DEMO = [
  ["Controller", "controller@klepsy.test"],
  ["Bestuurder", "bestuurder@klepsy.test"],
  ["Beheerder", "beheerder@klepsy.test"],
];

export default function Login() {
  const { setUser } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState(TOON_DEMO ? "controller@klepsy.test" : "");
  const [password, setPassword] = useState(TOON_DEMO ? "Welkom2026!" : "");
  const [code, setCode] = useState("");
  const [stage, setStage] = useState<"login" | "2fa">("login");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const doLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api.post("/api/auth/login", { email, password });
      if (r.twofa_required) {
        setStage("2fa");
      } else {
        setUser(r.user);
        navigate("/dashboard");
      }
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const doVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api.post("/api/auth/2fa/verify", { code });
      setUser(r.user);
      navigate("/dashboard");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-plane p-6">
      <div className="w-full max-w-4xl overflow-hidden rounded-3xl border border-line bg-surface shadow-2xl shadow-navy/10 md:grid md:grid-cols-2">
        {/* Left brand panel */}
        <div className="relative hidden flex-col justify-between overflow-hidden bg-navy p-9 text-white md:flex">
          <div className="pointer-events-none absolute -right-16 -top-16 h-64 w-64 rounded-full bg-brand-500/20 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-24 -left-10 h-64 w-64 rounded-full bg-accent-500/10 blur-3xl" />
          <div className="relative flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/15">
              <span className="font-display text-[19px] font-bold">K</span>
            </div>
            <span className="font-display text-xl font-semibold tracking-tight">Klepsy</span>
          </div>
          <div className="relative">
            <h1 className="font-display text-[28px] font-semibold leading-[1.15] tracking-tight">Liquiditeit in de tijd</h1>
            <p className="mt-4 text-[14px] leading-relaxed text-white/60">
              Van begroting naar kasstroom — per grootboekrekening en kostenplaats, met realisatie,
              open posten en verplichtingen. Elke euro herleidbaar naar zijn herkomst.
            </p>
          </div>
          <p className="relative text-[12px] font-medium tracking-wide text-white/40">PO · VO · MBO · HBO · WO · zorg · kinderopvang</p>
        </div>

        {/* Right form */}
        <div className="p-9">
          <h2 className="font-display text-[20px] font-semibold tracking-tight text-ink">{stage === "login" ? "Inloggen" : "Tweestapsverificatie"}</h2>
          <p className="mt-1 text-[13px] text-muted">
            {stage === "login" ? "Log in met je account." : "Voer de 6-cijferige code uit je authenticator-app in, of een herstelcode."}
          </p>

          {error && <div className="mt-4 rounded-lg border border-[#f3cccc] bg-[#fdeaea] px-3 py-2 text-[13px] text-[#b83232]">{error}</div>}

          {stage === "login" ? (
            <form onSubmit={doLogin} className="mt-5 space-y-3">
              <label className="block">
                <span className="text-[12.5px] font-medium text-ink-soft">E-mailadres</span>
                <input className="focusable mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-[14px]" value={email} onChange={(e) => setEmail(e.target.value)} type="email" autoComplete="username" required />
              </label>
              <label className="block">
                <span className="text-[12.5px] font-medium text-ink-soft">Wachtwoord</span>
                <input className="focusable mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-[14px]" value={password} onChange={(e) => setPassword(e.target.value)} type="password" autoComplete="current-password" required />
              </label>
              <Button type="submit" disabled={busy} className="w-full">{busy ? "Bezig…" : "Inloggen"}</Button>
            </form>
          ) : (
            <form onSubmit={doVerify} className="mt-5 space-y-3">
              <input
                autoFocus
                className="focusable w-full rounded-lg border border-line bg-surface px-3 py-2 text-center text-[22px] tracking-[0.4em] tnum"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="000000"
                autoComplete="one-time-code"
                maxLength={9}
              />
              <Button type="submit" disabled={busy} className="w-full">{busy ? "Controleren…" : "Verifiëren"}</Button>
              <button type="button" className="w-full text-[13px] text-muted hover:text-ink-soft" onClick={() => setStage("login")}>
                ← Terug
              </button>
            </form>
          )}

          {stage === "login" && TOON_DEMO && (
            <div className="mt-6 border-t border-line pt-4">
              <p className="text-[11.5px] font-medium uppercase tracking-wide text-muted">Demo-accounts (wachtwoord: Welkom2026!)</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {DEMO.map(([label, mail]) => (
                  <button key={mail} onClick={() => setEmail(mail)} className="rounded-full border border-line bg-plane px-2.5 py-1 text-[12px] text-ink-soft hover:border-brand-300 hover:text-brand-700">
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
