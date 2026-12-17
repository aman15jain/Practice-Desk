import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errMsg } from "../services/api";
import type { Invite, Member } from "../types/api";

interface CMember { id: string; user_id: string; email: string; full_name: string; role: string }
import { useAuth } from "../context/Auth";
import { Badge, Button, Card, ErrorBox, Input, Label, Spinner } from "../components/ui";

export default function Team() {
  const { me, activeClient } = useAuth();
  const qc = useQueryClient();
  const firmId = me?.firms[0]?.firm.id;
  const members = useQuery({ queryKey: ["members", firmId], enabled: !!firmId,
    queryFn: async () => (await api.get<Member[]>(`/api/firms/${firmId}/members`)).data });
  const [email, setEmail] = useState(""); const [role, setRole] = useState("accountant"); 
  const [invite, setInvite] = useState<Invite | null>(null);
  const inv = useMutation({
    mutationFn: async () => (await api.post<Invite>(`/api/firms/${firmId}/invitations`,
      { email, role, client_id: role === "client_user" ? activeClient?.id ?? null : null })).data,
    onSuccess: (i) => { setInvite(i); setEmail(""); },
  });
  const setMemberRole = useMutation({
    mutationFn: async (v: { id: string; role: string }) => api.patch(`/api/members/${v.id}`, { role: v.role }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["members"] }),
  });
  const remove = useMutation({
    mutationFn: async (id: string) => api.delete(`/api/members/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["members"] }),
  });
  const submit = (e: FormEvent) => { e.preventDefault(); inv.mutate(); };

  const cid = activeClient?.id;
  const cm = useQuery({ queryKey: ["client-members", cid], enabled: !!cid,
    queryFn: async () => (await api.get<CMember[]>(`/api/clients/${cid}/members`)).data });
  const [mEmail, setMEmail] = useState(""); const [mRole, setMRole] = useState("accountant"); const [mNote, setMNote] = useState<string | null>(null);
  const addM = useMutation({
    mutationFn: async () => (await api.post(`/api/clients/${cid}/members`, { email: mEmail, role: mRole })).data,
    onSuccess: (d) => { if ("token" in d) setInvite(d as Invite); setMNote("token" in d ? "No account with that email yet: an invitation was created; share the link shown in the Invite card above." : "Access granted."); setMEmail(""); qc.invalidateQueries({ queryKey: ["client-members"] }); },
  });
  const delM = useMutation({
    mutationFn: async (id: string) => api.delete(`/api/clients/${cid}/members/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["client-members"] }),
  });
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Team &amp; access</h1>
      <Card className="p-4">
        <h2 className="mb-2 font-medium">Invite someone</h2>
        <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
          <div className="w-64"><Label>Email</Label><Input type="email" aria-label="Invite email" value={email} onChange={(e) => setEmail(e.target.value)} required /></div>
          <div><Label>Role</Label>
            <select aria-label="Invite role" className="rounded-md border border-slate-300 bg-white px-2 py-2 text-sm" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="accountant">Accountant</option><option value="admin">Admin</option><option value="client_user">Client user (single workspace)</option>
            </select></div>
          {role === "client_user" && <div className="pb-2 text-sm text-slate-600">Workspace: <b>{activeClient?.name ?? "none selected"}</b></div>}
          <Button type="submit" disabled={inv.isPending || (role === "client_user" && !activeClient)}>Create invitation</Button>
        </form>
        {role === "client_user" && !activeClient && <p className="mt-2 text-xs text-amber-700">Select a client workspace first: a client user belongs to exactly one.</p>}
        {inv.error && <div className="mt-2"><ErrorBox message={errMsg(inv.error)} /></div>}
        {invite && (
          <div className="mt-3 rounded-md bg-emerald-50 p-3 text-sm">Invitation for <b>{invite.email}</b> ({invite.role}). Share this link — shown once:
            <div className="mt-1 break-all font-mono text-xs">{`${location.origin}/register?invite=${invite.token}`}</div></div>)}
      </Card>
      <Card className="p-4">
        <h2 className="mb-2 font-medium">Firm members</h2>
        {members.isLoading ? <Spinner /> : members.error ? <ErrorBox message={errMsg(members.error)} /> : (
          <table className="w-full text-sm"><thead className="text-left text-xs uppercase text-slate-500"><tr><th className="py-1">Name</th><th>Email</th><th>Role</th><th /></tr></thead>
            <tbody>{members.data!.map((m) => (
              <tr key={m.id} className="border-t">
                <td className="py-2">{m.full_name}</td><td>{m.email}</td>
                <td>{m.role === "owner" ? <Badge tone="violet">owner</Badge> : (
                  <select aria-label={`Role of ${m.email}`} className="rounded border border-slate-300 px-1 py-0.5" value={m.role} onChange={(e) => setMemberRole.mutate({ id: m.id, role: e.target.value })}>
                    <option value="admin">admin</option><option value="accountant">accountant</option></select>)}</td>
                <td className="text-right">{m.role !== "owner" && <Button variant="ghost" onClick={() => remove.mutate(m.id)}>Remove</Button>}</td>
              </tr>))}</tbody></table>)}
        {(setMemberRole.error || remove.error) && <div className="mt-2"><ErrorBox message={errMsg(setMemberRole.error ?? remove.error)} /></div>}
      </Card>
      {activeClient && (
        <Card className="p-4">
          <h2 className="mb-1 font-medium">Access to {activeClient.name}</h2>
          <p className="mb-3 text-xs text-slate-500">Firm owners/admins always have access. Accountants see this client only if assigned here.</p>
          <form onSubmit={(e) => { e.preventDefault(); setMNote(null); addM.mutate(); }} className="mb-3 flex flex-wrap items-end gap-3">
            <div className="w-64"><Label>Member email</Label><Input type="email" aria-label="Member email" value={mEmail} onChange={(e) => setMEmail(e.target.value)} required /></div>
            <select aria-label="Member role" className="rounded-md border border-slate-300 bg-white px-2 py-2 text-sm" value={mRole} onChange={(e) => setMRole(e.target.value)}>
              <option value="accountant">Accountant</option><option value="client_user">Client user</option></select>
            <Button type="submit" disabled={addM.isPending}>Grant access</Button>
          </form>
          {mNote && <div className="mb-2 text-sm text-emerald-700">{mNote}</div>}
          {(addM.error || delM.error) && <ErrorBox message={errMsg(addM.error ?? delM.error)} />}
          {cm.isLoading ? <Spinner /> : (
            <ul className="divide-y text-sm">{cm.data?.map((m) => (
              <li key={m.id} className="flex items-center justify-between py-2"><span>{m.full_name} · {m.email} <Badge tone="violet">{m.role}</Badge></span>
                <Button variant="ghost" onClick={() => delM.mutate(m.id)}>Remove</Button></li>))}
              {cm.data?.length === 0 && <li className="py-2 text-slate-500">No explicit assignments.</li>}</ul>)}
        </Card>)}
    </div>
  );
}
