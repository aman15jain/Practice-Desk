import { Navigate, Route, Routes } from "react-router-dom";
import { ReactNode } from "react";
import { useAuth } from "./context/Auth";
import AppLayout from "./layouts/AppLayout";
import { Spinner } from "./components/ui";
import LoginPage from "./pages/Login";
import RegisterPage from "./pages/Register";
import Dashboard from "./pages/Dashboard";
import Clients from "./pages/Clients";
import Documents from "./pages/Documents";
import DocumentInspector from "./pages/DocumentInspector";
import Chat from "./pages/Chat";
import Team from "./pages/Team";

function Protected({ children }: { children: ReactNode }) {
  const { me, loading } = useAuth();
  if (loading) return <div className="p-10"><Spinner /></div>;
  return me ? <>{children}</> : <Navigate to="/login" replace />;
}
function Home() {
  const { me } = useAuth();
  return me && me.firms.length === 0 ? <Navigate to="/clients" replace /> : <Dashboard />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route element={<Protected><AppLayout /></Protected>}>
        <Route path="/" element={<Home />} />
        <Route path="/clients" element={<Clients />} />
        <Route path="/clients/:clientId/documents" element={<Documents />} />
        <Route path="/clients/:clientId/chat" element={<Chat />} />
        <Route path="/documents/:documentId" element={<DocumentInspector />} />
        <Route path="/team" element={<Team />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
