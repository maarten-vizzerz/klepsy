import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Shell from "./components/Shell";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Beveiliging from "./pages/Beveiliging";
import Gebruikers from "./pages/Gebruikers";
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

  // verplichte stappen eerst (tijdelijk wachtwoord, 2FA voor controller/beheerder): zonder zijbalk
  if (user.moet_wachtwoord_wijzigen || user.moet_2fa_instellen) return <Beveiliging verplicht />;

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
        <Route path="/beveiliging" element={<Beveiliging />} />
        <Route path="/2fa" element={<Navigate to="/beveiliging" replace />} />
        <Route path="/gebruikers" element={user.role === "BEHEERDER" ? <Gebruikers /> : <Navigate to="/dashboard" replace />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
