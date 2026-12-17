import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { api, fetchBlob } from "../services/api";
import type { Extraction } from "../types/api";
import { Button, ErrorBox, Spinner } from "./ui";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

export interface Highlight { page: number; bbox: number[] | null; label?: string; tone?: "primary" | "warn" }
interface Props { documentId: string; contentType: string; page: number; onPage: (p: number) => void; highlights?: Highlight[]; maxHeight?: string }

/** Renders the ORIGINAL file (pdf.js canvas for PDFs, <img> for images) with bbox overlays positioned in page-relative percent. */
export default function DocumentViewer({ documentId, contentType, page, onPage, highlights = [], maxHeight = "75vh" }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [numPages, setNumPages] = useState(1);
  const [err, setErr] = useState<string | null>(null);
  const [dims, setDims] = useState<{ w: number; h: number } | null>(null);
  const [imgUrl, setImgUrl] = useState<string | null>(null);
  const [pdf, setPdf] = useState<pdfjs.PDFDocumentProxy | null>(null);
  const isPdf = contentType === "application/pdf";

  const ext = useQuery({ queryKey: ["extraction", documentId], queryFn: async () => (await api.get<Extraction>(`/api/documents/${documentId}/extraction`)).data });

  useEffect(() => {
    let dead = false; let url: string | null = null;
    setErr(null); setPdf(null); setImgUrl(null);
    fetchBlob(`/api/documents/${documentId}/file`).then(async (blob) => {
      if (dead) return;
      if (isPdf) {
        const doc = await pdfjs.getDocument({ data: new Uint8Array(await blob.arrayBuffer()) }).promise;
        if (!dead) { setPdf(doc); setNumPages(doc.numPages); }
      } else { url = URL.createObjectURL(blob); setImgUrl(url); setNumPages(1); }
    }).catch((e) => !dead && setErr(e?.message ?? "Could not load the original file"));
    return () => { dead = true; if (url) URL.revokeObjectURL(url); };
  }, [documentId, isPdf]);

  useEffect(() => {
    if (!pdf) return;
    let cancelled = false;
    (async () => {
      const p = await pdf.getPage(Math.min(Math.max(page, 1), pdf.numPages));
      const vp = p.getViewport({ scale: 1.4 });
      const c = canvas.current; if (!c || cancelled) return;
      c.width = vp.width; c.height = vp.height;
      const base = p.getViewport({ scale: 1 }); setDims({ w: base.width, h: base.height });
      await p.render({ canvasContext: c.getContext("2d")!, viewport: vp }).promise;
    })().catch((e) => !cancelled && setErr(String(e)));
    return () => { cancelled = true; };
  }, [pdf, page]);

  // Coordinates from the API are in the extraction page's own units (PDF points, or OCR image pixels).
  const pg = ext.data?.pages.find((p) => p.page === page);
  const pw = pg?.width ?? dims?.w ?? 1; const ph = pg?.height ?? dims?.h ?? 1;
  const here = highlights.filter((h) => h.page === page && h.bbox && h.bbox.length === 4);

  return (
    <div>
      <div className="mb-2 flex items-center gap-2 text-sm">
        <Button variant="outline" disabled={page <= 1} onClick={() => onPage(page - 1)}>Prev</Button>
        <span data-testid="page-indicator">Page {page} / {numPages}</span>
        <Button variant="outline" disabled={page >= numPages} onClick={() => onPage(page + 1)}>Next</Button>
      </div>
      {err && <ErrorBox message={err} />}
      <div className="overflow-auto rounded border bg-slate-100" style={{ maxHeight }}>
        {!pdf && !imgUrl && !err && <div className="p-6"><Spinner /></div>}
        <div className="relative inline-block">
          {isPdf ? <canvas ref={canvas} className="block max-w-full" /> : imgUrl && <img src={imgUrl} alt="document page" className="block max-w-full" />}
          {here.map((h, i) => {
            const [x0, y0, x1, y1] = h.bbox!;
            return <div key={i} data-testid="bbox-highlight" title={h.label}
              className={`pointer-events-none absolute border-2 ${h.tone === "warn" ? "border-amber-500 bg-amber-300/30" : "border-brand-600 bg-brand-500/20"}`}
              style={{ left: `${(x0 / pw) * 100}%`, top: `${(y0 / ph) * 100}%`, width: `${((x1 - x0) / pw) * 100}%`, height: `${((y1 - y0) / ph) * 100}%` }} />;
          })}
        </div>
      </div>
    </div>
  );
}
