import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { Card, CardHeader } from "../components/ui";

/** Placeholder — saldoverloop, laagste punt en signaleringen volgen in fase 1 (zie docs/ONTWERP.md §7). */
export default function Dashboard() {
  const health = useQuery({ queryKey: ["health"], queryFn: () => api.get("/api/health") });
  return (
    <div className="space-y-6">
      <h1 className="font-display text-[24px] font-semibold tracking-tight text-ink">Dashboard</h1>
      <Card>
        <CardHeader title="Saldoverloop" sub="Volgt in fase 1: saldo per maand, laagste punt, signaleringen" />
        <p className="p-5 text-[14px] text-ink-soft">
          Backend: {health.isLoading ? "…" : health.data?.status === "ok" ? "verbonden" : "niet bereikbaar"}
        </p>
      </Card>
    </div>
  );
}
