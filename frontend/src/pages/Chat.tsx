import { FormEvent, useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, errMsg } from "../services/api";
import type { Answer, Citation, DocList, Evidence, SearchOut } from "../types/api";
import DocumentViewer from "../components/DocumentViewer";
import { Badge, Button, Card, Empty, ErrorBox, Input, Spinner } from "../components/ui";
import { useAuth } from "../context/Auth";

interface Turn { q: string; a?: Answer; search?: SearchOut; error?: string; pending?: boolean }

export default function ChatPage() {
  // key => full state reset whenever the workspace changes (no stale answers from another client)
  const { clientId } = useParams();
  return <ChatInner key={clientId} clientId={clientId!} />;
}

function ChatInner({ clientId }: { clientId: string }) {
  const { me } = useAuth();
  const client = me?.clients.find((c) => c.id === clientId);
  const docs = useQuery({ queryKey: ["documents", clientId, "READY"],
    queryFn: async () => (await api.get<DocList>(`/api/clients/${clientId}/documents`, { params: { status: "READY", limit: 200 } })).data });
  const [docId, setDocId] = useState(""); const [q, setQ] = useState(""); const [mode, setMode] = useState<"ask" | "search">("ask");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [view, setView] = useState<Citation | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [turns]);

  const ask = useMutation({
    mutationFn: async (question: string) => {
      if (mode === "search") {
        return { search: (await api.post<SearchOut>("/api/search", { client_id: clientId, query: question, document_id: docId || null })).data };
      }
      const a = (await api.post<Answer>("/api/chat/ask", { client_id: clientId, question, session_id: sessionId, document_id: docId || null })).data;
      return { a };
    },
    onMutate: (question) => setTurns((t) => [...t, { q: question, pending: true }]),
    onSuccess: (r) => {
      if (r.a) setSessionId(r.a.session_id);
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { q: x.q, ...r } : x)));
    },
    onError: (e) => setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { q: x.q, error: errMsg(e) } : x))),
  });
  const submit = (e: FormEvent) => { e.preventDefault(); if (q.trim().length < 2 || ask.isPending) return; ask.mutate(q.trim()); setQ(""); };
  const readyCount = docs.data?.items.length ?? 0;

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="flex h-[calc(100vh-3rem)] flex-col">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-2xl font-semibold">Ask about {client?.name ?? "this client"}</h1>
          <div className="flex items-center gap-2 text-sm">
            <select aria-label="Document scope" className="max-w-[16rem] rounded-md border border-slate-300 bg-white px-2 py-2" value={docId} onChange={(e) => setDocId(e.target.value)}>
              <option value="">All ready documents ({readyCount})</option>
              {docs.data?.items.map((d) => <option key={d.id} value={d.id}>{d.original_filename}</option>)}
            </select>
            <select aria-label="Mode" className="rounded-md border border-slate-300 bg-white px-2 py-2" value={mode} onChange={(e) => setMode(e.target.value as "ask" | "search")}>
              <option value="ask">Ask AI (cited answer)</option><option value="search">Search only (evidence)</option></select>
          </div>
        </div>
        <div className="flex-1 space-y-4 overflow-auto rounded-lg border bg-white p-4">
          {docs.isLoading && <Spinner />}
          {!docs.isLoading && readyCount === 0 && <Empty>No READY documents in this workspace yet. Upload and wait for processing to finish, then ask questions here.</Empty>}
          {turns.length === 0 && readyCount > 0 && <Empty>Ask a question about this client's documents. Answers cite the exact page and passage; if the documents don't contain the answer, you'll be told.</Empty>}
          {turns.map((t, i) => (
            <div key={i} className="space-y-2">
              <div className="ml-auto max-w-[85%] rounded-lg bg-brand-600 px-3 py-2 text-sm text-white">{t.q}</div>
              {t.pending && <div className="flex items-center gap-2 text-sm text-slate-500"><Spinner />Searching documents…</div>}
              {t.error && <ErrorBox message={t.error} />}
              {t.a && <AnswerCard a={t.a} onCite={setView} />}
              {t.search && <SearchCard s={t.search} onCite={setView} />}
            </div>))}
          <div ref={end} />
        </div>
        <form onSubmit={submit} className="mt-3 flex gap-2">
          <Input aria-label="Question" placeholder="e.g. What is the incident notice deadline?" value={q} onChange={(e) => setQ(e.target.value)} disabled={readyCount === 0} />
          <Button type="submit" disabled={ask.isPending || readyCount === 0}>{mode === "ask" ? "Ask" : "Search"}</Button>
        </form>
      </div>
      <Card className="p-3 xl:sticky xl:top-6 xl:self-start">
        {view ? (
          <>
            <div className="mb-2 text-sm"><b>{view.document_name}</b> · page {view.page}<button className="ml-3 text-xs text-slate-500 underline" onClick={() => setView(null)}>close</button></div>
            <ViewerForCitation c={view} onPage={(p) => setView({ ...view, page: p, bbox: p === view.page ? view.bbox : null })} />
          </>) : <Empty>Click a citation to open the source page with the cited passage highlighted.</Empty>}
      </Card>
    </div>
  );
}

function ViewerForCitation({ c, onPage }: { c: Citation; onPage: (p: number) => void }) {
  const d = useQuery({ queryKey: ["document", c.document_id], queryFn: async () => (await api.get(`/api/documents/${c.document_id}`)).data });
  if (!d.data) return <Spinner />;
  return <DocumentViewer documentId={c.document_id} contentType={d.data.content_type} page={c.page} onPage={onPage}
    highlights={[{ page: c.page, bbox: c.bbox, label: c.label }]} maxHeight="70vh" />;
}

const CacheBadge = ({ cache, ms, v }: { cache: "HIT" | "MISS"; ms: number; v: number }) => (
  <span className="text-xs text-slate-500" data-testid="cache-indicator"><Badge tone={cache === "HIT" ? "green" : "slate"}>cache {cache}</Badge> retrieval {ms.toFixed(0)} ms · index v{v}</span>);

function CitationChip({ c, onCite }: { c: Citation; onCite: (c: Citation) => void }) {
  return <button onClick={() => onCite(c)} className="rounded border border-brand-100 bg-brand-50 px-2 py-0.5 text-xs text-brand-700 hover:bg-brand-100">[{c.label}] {c.document_name} · p{c.page}</button>;
}

function AnswerCard({ a, onCite }: { a: Answer; onCite: (c: Citation) => void }) {
  return (
    <div className="max-w-[95%] space-y-2 rounded-lg border bg-slate-50 p-3 text-sm" data-testid="answer-card">
      {a.llm_status === "unavailable" && <ErrorBox message={`AI answer generation is unavailable: ${a.llm_message ?? "no model configured"}. The retrieved evidence is shown below.`} />}
      {a.llm_status === "invalid_output" && <ErrorBox message={`The model returned an answer that failed citation validation, so it is not shown. ${a.llm_message ?? ""}`} />}
      {!a.found && a.llm_status !== "unavailable" ? <div className="font-medium text-amber-800">{a.answer}</div> : a.llm_status === "ok" && <div className="whitespace-pre-wrap">{a.answer}</div>}
      {a.conflicts.length > 0 && <div className="rounded border border-amber-300 bg-amber-50 p-2"><b>Conflicting or overriding passages:</b><ul className="ml-4 list-disc">{a.conflicts.map((c, i) => <li key={i}>{c}</li>)}</ul></div>}
      {a.limitations && <div className="text-xs italic text-slate-600">Limitations: {a.limitations}</div>}
      {a.citations.length > 0 && (
        <div className="space-y-2"><div className="text-xs font-medium uppercase text-slate-500">Evidence</div>
          {a.citations.map((c) => (
            <div key={c.label} className="rounded border bg-white p-2" data-testid="evidence-card">
              <CitationChip c={c} onCite={onCite} />{c.section_path && <span className="ml-2 text-xs text-slate-500">{c.section_path}</span>}
              <blockquote className="mt-1 border-l-2 border-slate-300 pl-2 text-xs text-slate-700">{c.quote}</blockquote></div>))}</div>)}
      <CacheBadge cache={a.cache} ms={a.retrieval_ms} v={a.index_version} />
    </div>);
}

function SearchCard({ s, onCite }: { s: SearchOut; onCite: (c: Citation) => void }) {
  return (
    <div className="space-y-2 rounded-lg border bg-slate-50 p-3 text-sm">
      {s.results.length === 0 ? <div className="text-amber-800">No matching evidence in the indexed documents.</div> :
        s.results.map((r: Evidence) => (
          <div key={r.label} className="rounded border bg-white p-2" data-testid="evidence-card">
            <CitationChip c={r} onCite={onCite} /><span className="ml-2 text-xs text-slate-500">score {r.score.toFixed(3)} · {r.sources.join("+")}</span>
            <blockquote className="mt-1 border-l-2 border-slate-300 pl-2 text-xs">{r.quote}</blockquote></div>))}
      <CacheBadge cache={s.cache} ms={s.retrieval_ms} v={s.index_version} />
    </div>);
}
