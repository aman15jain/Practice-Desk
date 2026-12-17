import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Download } from "lucide-react";
import { api, downloadJson, errMsg } from "../services/api";
import type { Doc, Extraction, Provenance } from "../types/api";
import DocumentViewer, { Highlight } from "../components/DocumentViewer";
import { Badge, Button, Card, Empty, ErrorBox, Spinner, StatusBadge } from "../components/ui";

type Tab = "fields" | "items" | "warnings" | "text";

export default function DocumentInspector() {
  const { documentId } = useParams();
  const doc = useQuery({ queryKey: ["document", documentId], queryFn: async () => (await api.get<Doc>(`/api/documents/${documentId}`)).data,
    refetchInterval: (q) => (q.state.data && ["QUEUED", "PROCESSING"].includes(q.state.data.status) ? 2000 : false) });
  const ready = doc.data?.status === "READY";
  const ext = useQuery({ queryKey: ["extraction", documentId], enabled: ready,
    queryFn: async () => (await api.get<Extraction>(`/api/documents/${documentId}/extraction`)).data });
  const [page, setPage] = useState(1); const [tab, setTab] = useState<Tab>("fields");
  const [hl, setHl] = useState<Highlight[]>([]);
  const focus = (p?: Provenance | null, label?: string, tone?: "primary" | "warn") => {
    if (!p) return; setPage(p.page); setHl([{ page: p.page, bbox: p.bbox, label, tone }]);
  };

  if (doc.isLoading) return <Spinner />;
  if (doc.error) return <ErrorBox message={errMsg(doc.error)} />;
  const d = doc.data!; const e = ext.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Link to={`/clients/${d.client_id}/documents`} className="text-xs text-brand-600 hover:underline">← Documents</Link>
          <h1 className="text-xl font-semibold">{d.original_filename}</h1>
          <div className="mt-1 flex items-center gap-2 text-xs text-slate-500"><StatusBadge status={d.status} />
            <span>{d.doc_type ?? "type pending"}</span><span>· {d.page_count ?? "?"} page(s)</span><span className="font-mono">sha256 {d.sha256.slice(0, 12)}…</span></div>
        </div>
        {ready && <Button variant="outline" onClick={() => downloadJson(`/api/exports/documents/${d.id}`, `extraction-${d.id}.json`)}><Download size={14} />Export JSON</Button>}
      </div>
      {!ready && <Card className="p-4 text-sm">{d.status === "FAILED" ? <ErrorBox message={`${d.error_stage}: ${d.error_message ?? d.error_code}`} /> : <div className="flex items-center gap-2"><Spinner />Still processing ({d.extraction_status} / {d.indexing_status})…</div>}</Card>}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card className="p-3"><DocumentViewer documentId={d.id} contentType={d.content_type} page={page} onPage={(p) => { setPage(p); setHl([]); }} highlights={hl} /></Card>
        <Card className="p-3">
          {!ready ? <Empty>Extraction results appear here once the document is READY.</Empty> : ext.isLoading ? <Spinner /> : ext.error ? <ErrorBox message={errMsg(ext.error)} /> : e && (
            <>
              <div className="mb-3 flex flex-wrap gap-2 text-sm">
                {(["fields", "items", "warnings", "text"] as Tab[]).map((t) => (
                  <Button key={t} variant={tab === t ? "primary" : "outline"} onClick={() => setTab(t)}>
                    {t === "fields" ? `Fields (${e.fields.length})` : t === "items" ? `Line items (${e.line_items.length})` : t === "warnings" ? `Warnings (${e.warnings.length})` : "Pages / OCR text"}</Button>))}
              </div>
              {tab === "fields" && (e.fields.length === 0 ? <Empty>No structured fields for this document type.</Empty> :
                <table className="w-full text-sm"><thead className="text-left text-xs uppercase text-slate-500"><tr><th>Field</th><th>Value</th><th>Source</th></tr></thead>
                  <tbody>{e.fields.map((f, i) => (
                    <tr key={i} className="cursor-pointer border-t hover:bg-slate-50" onClick={() => focus(f.provenance, f.name)}>
                      <td className="py-1.5 font-medium">{f.name}</td>
                      <td>{f.value ?? <span className="italic text-slate-400">null (not present)</span>}{f.provenance.needs_review && <span className="ml-1"><Badge tone="amber">review</Badge></span>}</td>
                      <td className="text-xs text-slate-500">p{f.provenance.page} · {f.provenance.method}{f.provenance.confidence != null && ` · ${Math.round(f.provenance.confidence * 100)}%`}</td></tr>))}</tbody></table>)}
              {tab === "items" && (e.line_items.length === 0 ? <Empty>No line items extracted.</Empty> :
                <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-left text-xs uppercase text-slate-500"><tr><th>#</th><th>SKU</th><th>Description</th><th className="text-right">Qty</th><th>Unit</th><th className="text-right">Unit price</th><th className="text-right">Amount</th><th>Src</th></tr></thead>
                  <tbody>{e.line_items.map((r) => (
                    <tr key={r.row_index} className="cursor-pointer border-t hover:bg-slate-50" onClick={() => focus(r.provenance, `row ${r.row_index + 1}`)}>
                      <td>{r.row_index + 1}</td><td>{r.sku ?? "—"}</td><td>{r.description ?? "—"}</td>
                      <td className="text-right">{r.quantity ?? "—"}</td><td>{r.unit ?? "—"}</td><td className="text-right">{r.unit_price ?? "—"}</td><td className="text-right">{r.amount ?? "—"}</td>
                      <td className="text-xs text-slate-500">p{r.provenance.page}{r.provenance.needs_review && " ⚠"}</td></tr>))}</tbody></table></div>)}
              {tab === "warnings" && (e.warnings.length === 0 ? <Empty>No validation warnings.</Empty> :
                <ul className="space-y-2 text-sm">{e.warnings.map((w, i) => (
                  <li key={i} className="cursor-pointer rounded border p-2 hover:bg-slate-50" onClick={() => focus(w.provenance, w.code, "warn")}>
                    <div className="flex items-center gap-2"><Badge tone={w.severity === "error" ? "red" : "amber"}>{w.severity}</Badge><span className="font-mono text-xs">{w.code}</span></div>
                    <div className="mt-1">{w.message}</div></li>))}</ul>)}
              {tab === "text" && (
                <div className="space-y-3">{e.pages.map((p) => (
                  <div key={p.page} className="rounded border p-2">
                    <div className="mb-1 flex items-center gap-2 text-xs"><button className="font-medium text-brand-600 underline" onClick={() => { setPage(p.page); setHl([]); }}>Page {p.page}</button>
                      <Badge tone={p.method === "ocr" ? "violet" : "slate"}>{p.method}</Badge>
                      {p.ocr_confidence != null && <span>OCR confidence {Math.round(p.ocr_confidence * 100)}%</span>}{p.needs_review && <Badge tone="amber">needs review</Badge>}</div>
                    <pre className="max-h-48 overflow-auto whitespace-pre-wrap text-xs">{p.text || "(no text)"}</pre></div>))}</div>)}
            </>)}
        </Card>
      </div>
    </div>
  );
}
