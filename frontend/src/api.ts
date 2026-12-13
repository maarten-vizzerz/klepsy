/** Dunne fetch-client. Sessiecookie gaat mee via de Vite-proxy (same-origin). */

async function handle(res: Response) {
  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  if (!res.ok) {
    let detail = res.statusText;
    if (ct.includes("application/json")) {
      const body = await res.json().catch(() => null);
      detail = body?.detail ?? detail;
    }
    const code = typeof detail === "object" && detail ? (detail as any).code : undefined;
    const melding = typeof detail === "string" ? detail : (detail as any)?.melding ?? JSON.stringify(detail);
    const err = new Error(melding);
    (err as any).status = res.status;
    (err as any).code = code;
    // vangnet: de server eist eerst een nieuw wachtwoord of 2FA, of de sessie is beëindigd
    // (niet voor /api/auth/*: die halen de status zelf op, anders ontstaat een lus)
    const authPad = res.url ? new URL(res.url).pathname.startsWith("/api/auth/") : false;
    if (!authPad && (code === "WACHTWOORD_WIJZIGEN" || code === "TWEE_FACTOR_INSTELLEN" || res.status === 401))
      window.dispatchEvent(new CustomEvent("klepsy:auth"));
    throw err;
  }
  if (ct.includes("application/json")) return res.json();
  return res.blob();
}

export const api = {
  get: (path: string) => fetch(path, { credentials: "include" }).then(handle),
  post: (path: string, body?: unknown) =>
    fetch(path, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).then(handle),
  put: (path: string, body?: unknown) =>
    fetch(path, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).then(handle),
  del: (path: string) => fetch(path, { method: "DELETE", credentials: "include" }).then(handle),
  upload: (path: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch(path, { method: "POST", credentials: "include", body: fd }).then(handle);
  },
};

export const eur = (n: number, opts: Intl.NumberFormatOptions = {}) =>
  new Intl.NumberFormat("nl-NL", { style: "currency", currency: "EUR", maximumFractionDigits: 0, ...opts }).format(n || 0);

export const num = (n: number) => new Intl.NumberFormat("nl-NL").format(n || 0);
export const pct = (n: number) => new Intl.NumberFormat("nl-NL", { style: "percent", maximumFractionDigits: 1 }).format(n || 0);
