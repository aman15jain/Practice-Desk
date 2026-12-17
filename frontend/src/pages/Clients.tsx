import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api, errMsg } from "../services/api";
import type { Client } from "../types/api";
import { useAuth } from "../context/Auth";
import { Badge, Button, Card, Empty, ErrorBox, Input, Label, Spinner } from "../components/ui";

export default function Clients() {
  const { me, canManage, refresh, setActiveClientId } = useAuth();
  const qc = useQueryClient(); const nav = useNavigate();
  const q = useQuery({ queryKey: ["clients"], queryFn: async () => (await api.get<Client[]>("/api/clients")).data, refetchInterval: 5000 });
  const [name, setName] = useState(""); const [email, setEmail] = useState("");
  const firmId = me?.firms[0]?.firm.id;
  const create = useMutation({
    mutationFn: async () => (await api.post<Client>("/api/clients", { firm_id: firmId, name, contact_email: email || null })).data,
    onSuccess: async (c) => { setName(""); setEmail(""); await refresh(); qc.invalidateQueries({ queryKey: ["clients"] }); setActiveClientId(c.id); nav(`/clients/${c.id}/documents`); },
  });
  const submit = (e: FormEvent) => { e.preventDefault(); create.mutate(); };
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Clients</h1>
      {canManage && (
        <Card className="p-4">
          <h2 className="mb-2 font-medium">Onboard a client</h2>
          <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
            <div className="w-64"><Label>Client name</Label><Input aria-label="Client name" value={name} onChange={(e) => setName(e.target.value)} required /></div>
            <div className="w-64"><Label>Contact email (optional)</Label><Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
            <Button type="submit" disabled={create.isPending}>Add client</Button>
          </form>
          {create.error && <div className="mt-2"><ErrorBox message={errMsg(create.error)} /></div>}
        </Card>)}
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox message={errMsg(q.error)} /> :
        q.data!.length === 0 ? <Empty>No client workspaces are visible to you yet.{canManage ? " Add your first client above." : " Ask a firm manager to assign you."}</Empty> : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {q.data!.map((c) => (
            <Card key={c.id} className="p-4">
              <div className="flex items-start justify-between">
                <div><div className="font-medium">{c.name}</div><div className="text-xs text-slate-500">{c.firm_name}</div></div>
                <Badge tone="violet">{c.role}</Badge>
              </div>
              <div className="mt-3 flex gap-2 text-xs">
                <Badge tone="slate">{c.doc_total} docs</Badge><Badge tone="green">{c.doc_ready} ready</Badge>
                {c.doc_processing > 0 && <Badge tone="blue">{c.doc_processing} processing</Badge>}
                {c.doc_failed > 0 && <Badge tone="red">{c.doc_failed} failed</Badge>}
              </div>
              <div className="mt-4 flex gap-2">
                <Link to={`/clients/${c.id}/documents`} onClick={() => setActiveClientId(c.id)}><Button variant="outline">Documents</Button></Link>
                <Link to={`/clients/${c.id}/chat`} onClick={() => setActiveClientId(c.id)}><Button variant="outline">Ask AI</Button></Link>
              </div>
            </Card>))}
        </div>)}
    </div>
  );
}
