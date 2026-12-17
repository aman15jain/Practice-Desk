export interface User { id: string; email: string; full_name: string }
export interface FirmWithRole { firm: { id: string; name: string }; role: string }
export interface ClientBrief { id: string; firm_id: string; firm_name: string; name: string; role: string }
export interface Me { user: User; firms: FirmWithRole[]; clients: ClientBrief[] }
export interface Client extends ClientBrief {
  contact_email: string | null; notes: string | null; index_version: number;
  doc_total: number; doc_ready: number; doc_processing: number; doc_failed: number;
}
export interface Activity { at: string; kind: string; document_id: string | null; client_id: string; client_name: string; message: string }
export interface Stats { clients: number; documents: number; ready: number; processing: number; failed: number; recent_activity: Activity[] }
export interface Doc {
  id: string; client_id: string; original_filename: string; content_type: string; size_bytes: number; sha256: string;
  page_count: number | null; doc_type: string | null; status: string; extraction_status: string; indexing_status: string;
  error_stage: string | null; error_code: string | null; error_message: string | null; created_at: string; ready_at: string | null;
}
export interface DocList { items: Doc[]; total: number; limit: number; offset: number }
export interface UploadItem {
  filename: string; result: "accepted" | "duplicate" | "rejected"; document_id: string | null; job_id: string | null;
  status: string | null; duplicate_of: string | null; message: string | null; code: string | null;
}
export interface Provenance { document_id: string; page: number; bbox: number[] | null; source_text: string | null; method: string; confidence: number | null; needs_review: boolean }
export interface FieldOut { name: string; value: string | null; value_type: string; provenance: Provenance }
export interface LineItem { row_index: number; sku: string | null; description: string | null; quantity: string | null; unit: string | null; unit_price: string | null; amount: string | null; extra: Record<string, unknown>; provenance: Provenance }
export interface Warning { code: string; severity: string; message: string; detail: Record<string, unknown>; provenance: Provenance | null }
export interface Page { page: number; method: string; width: number | null; height: number | null; ocr_confidence: number | null; needs_review: boolean; text: string; lines: unknown[]; tables: unknown[] }
export interface Extraction {
  document_id: string; filename: string; status: string; doc_type: string | null; page_count: number | null; currency: string | null;
  fields: FieldOut[]; line_items: LineItem[]; totals: Record<string, unknown>; warnings: Warning[]; pages: Page[];
}
export interface Citation { label: string; document_id: string; document_name: string; page: number; bbox: number[] | null; quote: string; context: string | null; section_path: string | null; chunk_id?: string | null }
export interface Evidence extends Citation { score: number; sources: string[] }
export interface Answer {
  session_id: string; message_id: string; answer: string; found: boolean; llm_status: "ok" | "unavailable" | "skipped" | "invalid_output";
  llm_message: string | null; citations: Citation[]; conflicts: string[]; limitations: string | null; cache: "HIT" | "MISS"; retrieval_ms: number; index_version: number;
}
export interface SearchOut { query: string; results: Evidence[]; cache: "HIT" | "MISS"; retrieval_ms: number; index_version: number }
export interface Member { id: string; user_id: string; email: string; full_name: string; role: string }
export interface Invite { id: string; email: string; role: string; client_id: string | null; expires_at: string; token: string }
