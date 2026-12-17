import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/Auth";
import { errMsg } from "../services/api";
import { Button, Card, ErrorBox, Input, Label } from "../components/ui";

export default function LoginPage() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState(""); const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { await login(email, password); nav("/"); } catch (x) { setErr(errMsg(x)); } finally { setBusy(false); }
  };
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm p-6">
        <h1 className="mb-1 text-xl font-semibold">Sign in to Practice Desk</h1>
        <p className="mb-4 text-sm text-slate-500">Evidence-first document workspace for accounting firms.</p>
        <form onSubmit={submit} className="space-y-3">
          <div><Label>Email</Label><Input type="email" aria-label="Email" value={email} onChange={(e) => setEmail(e.target.value)} required /></div>
          <div><Label>Password</Label><Input type="password" aria-label="Password" value={password} onChange={(e) => setPassword(e.target.value)} required /></div>
          {err && <ErrorBox message={err} />}
          <Button type="submit" className="w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
        </form>
        <p className="mt-4 text-sm text-slate-500">New here? <Link className="text-brand-600 underline" to="/register">Create an account</Link></p>
      </Card>
    </div>
  );
}
