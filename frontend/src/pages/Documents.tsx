import { DragEvent, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Upload, RotateCcw } from "lucide-react";
import { api, errMsg, errStatus } from "../services/api";
import type { Doc, DocList, UploadItem } from "../types/api";
import { Badge, Button, Card, Empty, ErrorBox, Input, Spinner, StatusBadge } from "../components/ui";
import { fmtBytes, fmtDate } from "../utils/cn";

const ACCEPT = ".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg";

export default function Documents() {
  const { clientId } = useParams();
  const qc = useQueryClient();
  const [status, setStatus] = useState(""); const [search, setSearch] = useState("");
  const [drag, setDrag] = useState(false); const [results, setResults] = useState<UploadItem[]>([]);
  const [uploadErr, setUploadErr] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const list = useQuery({
    queryKey: ["documents", clientId, status, search],
    queryFn: async () => (await api.get<DocList>(`/api/clients/${clientId}/documents`, { params: { status: status || undefined, q: search || undefined } })).data,
    // Poll only while something is still moving through the pipeline.
    refetchInterval: (q) => (q.state.data?.items.some((d) => d.status === "QUEUED" || d.status === "PROCESSING") ? 2000 : false),
  });

  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const fd = new FormData(); files.forEach((f) => fd.append("files", f));
      try { return (await api.post<{ results: UploadItem[] }>(`/api/clients/${clientId}/documents/upload`, fd)).data.results; }
      catch (e: any) { if (errStatus(e) === 422 && e.response?.data?.results) return e.response.data.results as UploadItem[]; throw e; }
    },
    onSuccess: (r) => { setResults(r); setUploadErr(null); qc.invalidateQueries({ queryKey: ["documents", clientId] }); qc.invalidateQueries({ queryKey: ["clients"] }); },
    onError: (e) => setUploadErr(errMsg(e)),
  });
  const retry = useMutation({
    mutationFn: async (id: string) => api.post(`/api/documents/${id}/retry`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["documents", clientId] }),
  });

  const pick = (fl: FileList | null) => { if (fl && fl.length) upload.mutate(Array.from(fl)); };
  const drop = (e: DragEvent) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files); };

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold">Documents</h1>
      <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={drop}
        onClick={() => input.current?.click()} data-testid="dropzone"
        className={`cursor-pointer rounded-lg border-2 border-dashed p-8 text-center text-sm ${drag ? "border-brand-500 bg-brand-50" : "border-slate-300 bg-white"}`}>
        <Upload className="mx-auto mb-2 text-slate-400" />
        Drag &amp; drop PDF / PNG / JPEG files here, or click to choose (batch upload supported)
        <input ref={input} type="file" multiple accept={ACCEPT} className="hidden" data-testid="file-input"
          onChange={(e) => { pick(e.target.files); e.target.value = ""; }} />
      </div>
      {upload.isPending && <div className="flex items-center gap-2 text-sm"><Spinner /> Uploading…</div>}
      {uploadErr && <ErrorBox message={uploadErr} />}
      {results.length > 0 && (
        <Card className="p-3 text-sm" data-testid="upload-results">
          <div className="mb-1 font-medium">Upload result</div>
          <ul className="space-y-1">{results.map((r, i) => (
            <li key={i} className="flex items-center gap-2">
              <Badge tone={r.result === "accepted" ? "green" : r.result === "duplicate" ? "amber" : "red"}>{r.result}</Badge>
              <span>{r.filename}</span>
              {r.result === "duplicate" && <span className="text-slate-500">— identical content already uploaded{r.duplicate_of && <> (<Link className="text-brand-600 underline" to={`/documents/${r.duplicate_of}`}>view existing</Link>)</>}</span>}
              {r.result === "rejected" && <span className="text-red-600">— {r.message}</span>}
            </li>))}</ul>
        </Card>)}
      <div className="flex flex-wrap items-center gap-3">
        <div className="w-64"><Input placeholder="Search filename…" aria-label="Search filename" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
        <select aria-label="Status filter" className="rounded-md border border-slate-300 bg-white px-2 py-2 text-sm" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>{["QUEUED", "PROCESSING", "READY", "FAILED"].map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      {list.isLoading ? <Spinner /> : list.error ? <ErrorBox message={errMsg(list.error)} /> :
        list.data!.items.length === 0 ? <Empty>No documents match. Upload files above to start extraction.</Empty> : (
        <Card><table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="p-3">File</th><th>Type</th><th>Pages</th><th>Size</th><th>Status</th><th>Uploaded</th><th /></tr></thead>
          <tbody>{list.data!.items.map((d: Doc) => (
            <tr key={d.id} className="border-t align-top">
              <td className="p-3"><Link className="font-medium text-brand-600 hover:underline" to={`/documents/${d.id}`}>{d.original_filename}</Link>
                {d.status === "FAILED" && <div className="mt-1 text-xs text-red-600">{d.error_stage}: {d.error_message ?? d.error_code}</div>}</td>
              <td>{d.doc_type ?? "—"}</td><td>{d.page_count ?? "—"}</td><td>{fmtBytes(d.size_bytes)}</td>
              <td><div className="space-y-1"><StatusBadge status={d.status} />
                <div className="text-[11px] text-slate-500">extract: {d.extraction_status} · index: {d.indexing_status}</div></div></td>
              <td>{fmtDate(d.created_at)}</td>
              <td>{d.status === "FAILED" && <Button variant="outline" onClick={() => retry.mutate(d.id)} disabled={retry.isPending}><RotateCcw size={14} />Retry</Button>}</td>
            </tr>))}</tbody></table>
          <div className="border-t p-2 text-xs text-slate-500">{list.data!.total} document(s)</div></Card>)}
      {retry.error && <ErrorBox message={errMsg(retry.error)} />}
    </div>
  );
}
