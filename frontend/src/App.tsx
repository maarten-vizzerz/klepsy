import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Shell from "./components/Shell";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import TweeFA from "./pages/TweeFA";
import Liquiditeit from "./pages/Liquiditeit";
import Prognoses from "./pages/Prognoses";
import Begrotingen from "./pages/Begrotingen";
import Bank from "./pages/Bank";
import Patronen from "./pages/Patronen";
import Koppelingen from "./pages/Koppelingen";
import Stamdata from "./pages/Stamdata";
import Realisatie from "./pages/Realisatie";
import OpenPosten from "./pages/OpenPosten";
import Verplichtingen from "./pages/Verplichtingen";
import Scenarios from "./pages/Scenarios";
import Vergelijken from "./pages/Vergelijken";
import Kengetallen from "./pages/Kengetallen";
import Rapport from "./pages/Rapport";

export default function App() {
  const { user, loading } = useAuth();

  if (loading)
    return (
      <div className="flex h-full items-center justify-center text-muted">Laden…</div>
    );

  if (!user) return (
    <Routes>
      <Route path="*" element={<Login />} />
    </Routes>
  );

  return (
    <Routes>
      <Route path="/login" element={<Navigate to="/" replace />} />
      <Route element={<Shell />}>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/liquiditeit" element={<Liquiditeit />} />
        <Route path="/prognoses" element={<Prognoses />} />
        <Route path="/begrotingen" element={<Begrotingen />} />
        <Route path="/bank" element={<Bank />} />
        <Route path="/patronen" element={<Patronen />} />
        <Route path="/stamdata" element={<Stamdata />} />
        <Route path="/koppelingen" element={<Koppelingen />} />
        <Route path="/realisatie" element={<Realisatie />} />
        <Route path="/open-posten" element={<OpenPosten />} />
        <Route path="/verplichtingen" element={<Verplichtingen />} />
        <Route path="/scenarios" element={<Scenarios />} />
        <Route path="/vergelijken" element={<Vergelijken />} />
        <Route path="/kengetallen" element={<Kengetallen />} />
        <Route path="/rapport" element={<Rapport />} />
        <Route path="/2fa" element={<TweeFA />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
