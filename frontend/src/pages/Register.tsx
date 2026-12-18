import { FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/Auth";
import { errMsg } from "../services/api";
import { Button, Card, ErrorBox, Input, Label } from "../components/ui";

/** Accepts either the bare token or the whole invitation link (…/register?invite=TOKEN) and returns just the token. */
export function extractInviteToken(raw: string): string {
  const v = raw.trim();
  const m = v.match(/[?&]invite=([^&#\s]+)/);
  return m ? decodeURIComponent(m[1]) : v;
}

export default function RegisterPage() {
  const { register } = useAuth();
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const [mode, setMode] = useState<"firm" | "invite">(sp.get("invite") ? "invite" : "firm");
  const [f, setF] = useState({ full_name: "", email: "", password: "", firm_name: "", invite_token: sp.get("invite") ?? "" });
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      await register({ full_name: f.full_name, email: f.email, password: f.password,
        ...(mode === "firm" ? { firm_name: f.firm_name } : { invite_token: extractInviteToken(f.invite_token) }) });
      nav("/");
    } catch (x) { setErr(errMsg(x)); } finally { setBusy(false); }
  };
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-md p-6">
        <h1 className="mb-3 text-xl font-semibold">Create your account</h1>
        <div className="mb-4 flex gap-2 text-sm">
          <Button type="button" variant={mode === "firm" ? "primary" : "outline"} onClick={() => setMode("firm")}>Start a new firm</Button>
          <Button type="button" variant={mode === "invite" ? "primary" : "outline"} onClick={() => setMode("invite")}>I have an invitation</Button>
        </div>
        <form onSubmit={submit} className="space-y-3">
          <div><Label>Full name</Label><Input aria-label="Full name" value={f.full_name} onChange={set("full_name")} required /></div>
          <div><Label>Email</Label><Input type="email" aria-label="Email" value={f.email} onChange={set("email")} required /></div>
          <div><Label>Password (min 10 characters)</Label><Input type="password" aria-label="Password" minLength={10} value={f.password} onChange={set("password")} required /></div>
          {mode === "firm"
            ? <div><Label>Firm name</Label><Input aria-label="Firm name" value={f.firm_name} onChange={set("firm_name")} required /></div>
            : <div><Label>Invitation token</Label><Input aria-label="Invitation token" value={f.invite_token} onChange={(e) => setF({ ...f, invite_token: extractInviteToken(e.target.value) })} placeholder="Paste the invitation link or token" required /></div>}
          {err && <ErrorBox message={err} />}
          <Button type="submit" className="w-full" disabled={busy}>{busy ? "Creating…" : "Create account"}</Button>
        </form>
        <p className="mt-4 text-sm text-slate-500">Already registered? <Link className="text-brand-600 underline" to="/login">Sign in</Link></p>
      </Card>
    </div>
  );
}
