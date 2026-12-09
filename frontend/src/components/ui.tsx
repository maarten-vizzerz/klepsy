import type { ReactNode } from "react";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`card-shadow rounded-2xl border border-line bg-surface ${className}`}>
      {children}
    </div>
  );
}

export function CardHeader({ title, sub, right }: { title: ReactNode; sub?: string; right?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
      <div>
        <h3 className="font-display text-[15px] font-semibold text-ink">{title}</h3>
        {sub && <p className="mt-0.5 text-[12.5px] text-muted">{sub}</p>}
      </div>
      {right}
    </div>
  );
}

export function Button({
  children,
  onClick,
  variant = "primary",
  size = "md",
  disabled,
  type = "button",
  className = "",
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "ghost" | "outline" | "danger" | "accent";
  size?: "sm" | "md";
  disabled?: boolean;
  type?: "button" | "submit";
  className?: string;
}) {
  const base =
    "focusable inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition disabled:opacity-40 disabled:cursor-not-allowed";
  const sizes = { sm: "px-2.5 py-1.5 text-[13px]", md: "px-3.5 py-2 text-[13.5px]" };
  const variants = {
    primary: "bg-brand-600 text-white shadow-sm shadow-brand-600/20 hover:bg-brand-700",
    accent: "bg-accent-600 text-white shadow-sm hover:bg-accent-500",
    outline: "border border-line bg-surface text-ink-soft hover:bg-plane hover:text-ink",
    ghost: "text-ink-soft hover:bg-plane",
    danger: "bg-bad text-white shadow-sm hover:brightness-95",
  };
  return (
    <button type={type} onClick={onClick} disabled={disabled} className={`${base} ${sizes[size]} ${variants[variant]} ${className}`}>
      {children}
    </button>
  );
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "good" | "warn" | "bad" | "brand" | "info" }) {
  const tones = {
    neutral: "bg-plane text-ink-soft border-line",
    good: "bg-[#eaf7ea] text-[#0a7a0a] border-[#cdeccd]",
    warn: "bg-[#fdf3e0] text-[#a5670a] border-[#f3e0bb]",
    bad: "bg-[#fdeaea] text-[#b83232] border-[#f3cccc]",
    brand: "bg-brand-50 text-brand-700 border-brand-100",
    info: "bg-[#eef4fd] text-brand-700 border-brand-100",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11.5px] font-medium ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function StatTile({
  label,
  value,
  delta,
  tone = "neutral",
  sub,
}: {
  label: string;
  value: string;
  delta?: string;
  tone?: "neutral" | "good" | "bad";
  sub?: string;
}) {
  return (
    <Card className="px-5 py-4">
      <p className="text-[11.5px] font-semibold uppercase tracking-[0.08em] text-muted">{label}</p>
      <p className="font-display mt-2 text-[27px] font-semibold leading-none tracking-tight text-ink tnum">{value}</p>
      {(delta || sub) && (
        <p className={`mt-2 text-[12.5px] ${tone === "good" ? "text-good" : tone === "bad" ? "text-bad" : "text-muted"}`}>
          {delta} {sub && <span className="text-muted">{sub}</span>}
        </p>
      )}
    </Card>
  );
}

export function GripIcon({ className = "" }: { className?: string }) {
  const dots = [3, 8, 13].flatMap((cy) => [2.5, 7.5].map((cx) => <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r="1.35" fill="currentColor" />));
  return (
    <svg viewBox="0 0 10 16" width="9" height="15" className={className} aria-hidden="true">{dots}</svg>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-muted">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-brand-500" />
      {label ?? "Laden…"}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-xl border border-dashed border-line bg-surface/50 px-5 py-10 text-center text-sm text-muted">{children}</div>;
}

export function Drawer({ open, onClose, title, children, width = "max-w-lg" }: { open: boolean; onClose: () => void; title: string; children: ReactNode; width?: string }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-black/25" onClick={onClose} />
      <div className={`relative flex h-full w-full ${width} flex-col bg-surface shadow-2xl`}>
        <div className="flex items-center justify-between border-b border-line px-5 py-4">
          <h3 className="font-display text-[15px] font-semibold tracking-tight">{title}</h3>
          <button onClick={onClose} className="focusable rounded-md p-1 text-muted hover:bg-plane" aria-label="Sluiten">✕</button>
        </div>
        <div className="flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}
