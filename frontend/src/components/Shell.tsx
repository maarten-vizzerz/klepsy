import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { ROLE_LABEL, useAuth } from "../auth";
import { PrognoseProvider } from "../prognose";

const NAV: ({ to: string; label: string; icon: string; roles?: string[] } | { section: string })[] = [
  { to: "/dashboard", label: "Dashboard", icon: "◧" },
  { to: "/liquiditeit", label: "Liquiditeitsbegroting", icon: "▤" },
  { to: "/prognoses", label: "Prognoses", icon: "◷" },
  { section: "Sturing" },
  { to: "/scenarios", label: "Scenario's", icon: "⑃" },
  { to: "/vergelijken", label: "Vergelijken", icon: "⇆" },
  { to: "/kengetallen", label: "Kengetallen", icon: "%" },
  { to: "/rapport", label: "Rapportage", icon: "▧" },
  { section: "Realisatie" },
  { to: "/realisatie", label: "Bank & realisatie", icon: "⇄" },
  { to: "/open-posten", label: "Open posten", icon: "◫" },
  { to: "/verplichtingen", label: "Verplichtingen", icon: "▭" },
  { section: "Inrichting" },
  { to: "/begrotingen", label: "Begrotingen", icon: "▦" },
  { to: "/bank", label: "Bankrekeningen", icon: "€" },
  { to: "/patronen", label: "Kasstroompatronen", icon: "◆" },
  { to: "/stamdata", label: "Stamdata", icon: "№" },
  { to: "/koppelingen", label: "Koppelingen", icon: "⇋" },
  { to: "/gebruikers", label: "Gebruikers", icon: "☺", roles: ["BEHEERDER"] },
];

export default function Shell() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  return (
    <div className="flex h-full bg-plane print:block print:h-auto print:bg-white">
      {/* Sidebar — diepe indigo-navy */}
      <aside className="flex w-64 shrink-0 flex-col bg-navy text-white print:hidden">
        <div className="flex items-center gap-3 px-5 pb-5 pt-6">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/15">
            <span className="font-display text-[17px] font-bold tracking-tight">K</span>
          </div>
          <div>
            <div className="font-display text-[17px] font-semibold leading-none tracking-tight">Klepsy</div>
            <div className="mt-1 text-[11px] font-medium text-white/45">liquiditeitsbegroting</div>
          </div>
        </div>

        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 py-2">
          {NAV.map((item, i) =>
            "section" in item ? (
              <div key={i} className="px-3 pb-1.5 pt-5 text-[10.5px] font-semibold uppercase tracking-[0.12em] text-white/35">
                {item.section}
              </div>
            ) : item.roles && !item.roles.includes(user!.role) ? null : (
              <NavLink
                key={item.to}
                to={item.to!}
                className={({ isActive }) =>
                  `group relative flex items-center gap-3 rounded-lg px-3 py-2 text-[13.5px] transition ${
                    isActive ? "bg-white/10 font-medium text-white" : "text-white/65 hover:bg-white/5 hover:text-white"
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    {isActive && <span className="absolute left-0 top-1.5 bottom-1.5 w-0.5 rounded-full bg-brand-400" />}
                    <span className="w-4 text-center text-[13px] opacity-60 group-hover:opacity-90">{item.icon}</span>
                    {item.label}
                  </>
                )}
              </NavLink>
            )
          )}
        </nav>

        <div className="border-t border-navy-line p-3">
          <div className="flex items-center gap-2.5 rounded-lg px-2.5 py-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-500/25 text-[12px] font-semibold text-white ring-1 ring-white/10">
              {user!.naam.split(" ").map((s) => s[0]).slice(0, 2).join("")}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13px] font-medium text-white">{user!.naam}</div>
              <div className="text-[11px] text-white/45">{ROLE_LABEL[user!.role] ?? user!.role}</div>
            </div>
          </div>
          <NavLink
            to="/beveiliging"
            className="focusable mt-1 block w-full rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-white/55 transition hover:bg-white/5 hover:text-white"
          >
            Wachtwoord en 2FA
          </NavLink>
          <button
            onClick={async () => { await logout(); navigate("/login"); }}
            className="focusable mt-1 w-full rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-white/55 transition hover:bg-white/5 hover:text-white"
          >
            Uitloggen
          </button>
        </div>
      </aside>

      {/* Werkruimte */}
      <PrognoseProvider>
        <main className="flex-1 overflow-y-auto print:overflow-visible">
          <div className="mx-auto max-w-[1600px] px-8 py-7 print:max-w-none print:p-0">
            <Outlet />
          </div>
        </main>
      </PrognoseProvider>
    </div>
  );
}
