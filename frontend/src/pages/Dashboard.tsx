import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, errMsg } from "../services/api";
import type { Stats } from "../types/api";
import { Card, Empty, ErrorBox, Spinner } from "../components/ui";
import { fmtDate } from "../utils/cn";

export default function Dashboard() {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: async () => (await api.get<Stats>("/api/dashboard")).data, refetchInterval: 5000 });
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorBox message={errMsg(q.error)} />;
  const s = q.data!;
  const tiles: [string, number][] = [["Clients", s.clients], ["Documents", s.documents], ["Ready", s.ready], ["Processing", s.processing], ["Failed", s.failed]];
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Dashboard</h1>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        {tiles.map(([k, v]) => (
          <Card key={k} className="p-4"><div className="text-xs uppercase text-slate-500">{k}</div><div className="text-3xl font-semibold" data-testid={`stat-${k}`}>{v}</div></Card>))}
      </div>
      <Card className="p-4">
        <h2 className="mb-3 font-medium">Recent activity</h2>
        {s.recent_activity.length === 0 ? <Empty>No activity yet. Upload a document to a client workspace.</Empty> : (
          <ul className="divide-y text-sm">
            {s.recent_activity.map((a, i) => (
              <li key={i} className="flex justify-between py-2">
                <span>{a.document_id ? <Link className="text-brand-600 hover:underline" to={`/documents/${a.document_id}`}>{a.message}</Link> : a.message}
                  <span className="ml-2 text-slate-400">· {a.client_name}</span></span>
                <span className="text-slate-400">{fmtDate(a.at)}</span>
              </li>))}
          </ul>)}
      </Card>
    </div>
  );
}
