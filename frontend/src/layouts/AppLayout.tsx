import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { FileText, LayoutDashboard, LogOut, MessageSquare, Users, Building2 } from "lucide-react";
import { useAuth } from "../context/Auth";
import { Badge } from "../components/ui";
import { cn } from "../utils/cn";

const link = ({ isActive }: { isActive: boolean }) =>
  cn("flex items-center gap-2 rounded-md px-3 py-2 text-sm", isActive ? "bg-brand-50 text-brand-700 font-medium" : "text-slate-600 hover:bg-slate-100");

export default function AppLayout() {
  const { me, activeClient, setActiveClientId, logout, canManage } = useAuth();
  const nav = useNavigate();
  const firm = me?.firms[0];
  const onlyClientUser = !firm; // client_user: no firm membership, only a workspace
  return (
    <div className="flex min-h-screen">
      <aside className="w-64 shrink-0 border-r border-slate-200 bg-white p-4">
        <div className="mb-4 text-lg font-semibold text-brand-700">Practice Desk</div>
        <div className="mb-4 space-y-1 rounded-md bg-slate-50 p-3 text-xs" data-testid="context-panel">
          <div className="font-medium">{me?.user.full_name}</div>
          <div className="text-slate-500">{me?.user.email}</div>
          <div>Firm: <b>{firm?.firm.name ?? activeClient?.firm_name ?? "—"}</b></div>
          <div className="flex items-center gap-1">Role: <Badge tone="violet">{firm?.role ?? activeClient?.role ?? "—"}</Badge></div>
        </div>
        <label className="mb-1 block text-xs font-medium text-slate-600" htmlFor="client-switch">Active client workspace</label>
        <select id="client-switch" className="mb-1 w-full rounded-md border border-slate-300 bg-white px-2 py-2 text-sm"
          value={activeClient?.id ?? ""} onChange={(e) => { setActiveClientId(e.target.value || null); nav(e.target.value ? `/clients/${e.target.value}/documents` : "/clients"); }}>
          <option value="">— select a client —</option>
          {me?.clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        {activeClient && <div className="mb-3 text-xs text-slate-500">Your role here: <b>{activeClient.role}</b></div>}
        <nav className="mt-3 space-y-1">
          {!onlyClientUser && <NavLink to="/" end className={link}><LayoutDashboard size={16} />Dashboard</NavLink>}
          <NavLink to="/clients" className={link}><Building2 size={16} />Clients</NavLink>
          {activeClient && <NavLink to={`/clients/${activeClient.id}/documents`} className={link}><FileText size={16} />Documents</NavLink>}
          {activeClient && <NavLink to={`/clients/${activeClient.id}/chat`} className={link}><MessageSquare size={16} />Ask AI</NavLink>}
          {canManage && <NavLink to="/team" className={link}><Users size={16} />Team</NavLink>}
        </nav>
        <button onClick={() => { logout(); nav("/login"); }} className="mt-6 flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm text-slate-600 hover:bg-slate-100">
          <LogOut size={16} />Sign out</button>
      </aside>
      <main className="min-w-0 flex-1 p-6"><Outlet /></main>
    </div>
  );
}
