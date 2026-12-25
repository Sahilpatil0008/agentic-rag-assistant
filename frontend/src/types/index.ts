/** API types, mirroring backend/app/schemas/schemas.py. */
export type Source = "documents" | "database" | "web";
export type RunStatus = "queued" | "running" | "completed" | "partial" | "insufficient" | "failed" | "cancelled" | "interrupted";
export type System = "agentic" | "baseline";

export interface Limits {
  max_sub_questions: number; max_retries: number; max_retrieval_ops: number; max_llm_calls: number;
  token_budget: number; cost_budget_usd: number; timeout_s: number; top_k: number;
}
export interface ResearchOptions {
  sources: Source[]; document_ids?: string[] | null; datasets?: string[] | null; limits?: Partial<Limits>; model?: string | null;
}
export interface PlannedTask { question: string; source: Source; depends_on: number[] }
export interface TraceStep {
  step: number; node: string; action: string; status: "running" | "success" | "warning" | "error"; duration_ms: number;
  detail: string; query: string; source: Source | ""; evidence_count: number | null; grade: number | null;
  retry_count: number; task: number | null; tasks: PlannedTask[] | null;
}
export interface Grade {
  evidence_score?: number; relevance_score?: number; coverage_score?: number; reliability_score?: number;
  recency_score?: number | null; confidence?: string; missing_information?: string; explanation?: string;
}
export interface Task {
  position: number; question: string; expected_evidence: string; source: Source; depends_on: number[]; status: string;
  retry_count: number; grade: Grade;
}
export interface Evidence {
  id: string; citation_number: number; task_position: number; source_type: "document" | "database" | "web"; source_name: string;
  source_ref: string; page_number: number | null; text: string; retrieval_score: number; evidence_grade: number;
  cited: boolean; retrieved_at: string;
  meta: { used?: boolean; columns?: string[]; rows?: (string | number | null)[][]; files?: string; published?: string; provider?: string };
}
export interface Verification {
  verified?: boolean; method?: string; claims_checked?: number; claims_supported?: number; contradiction?: string;
  removed?: { text: string; reason: string }[]; sub_questions?: number; sub_questions_answered?: number;
}
export interface RunSummary {
  id: string; session_id: string; system: System; question: string; status: RunStatus; model: string;
  tool_calls: number; retries: number; duration_ms: number; created_at: string;
}
export interface RunDetail extends RunSummary {
  answer: string; error: string; plan: { complexity?: string; reason?: string; stopped?: string; standalone_question?: string };
  verification: Verification; options: ResearchOptions; tasks: Task[]; evidence: Evidence[];
  usage: { llm_calls: number; input_tokens: number; output_tokens: number; cost_usd: number } | null;
  trace: TraceStep[]; session_runs: { id: string; question: string; status: RunStatus }[];
}
export interface Column { name: string; type: string }
export interface DocumentItem {
  id: string; filename: string; file_type: string; file_size: number; status: "pending" | "indexing" | "indexed" | "failed";
  stage: string; error: string; page_count: number | null; chunk_count: number; created_at: string; duplicate: boolean;
  datasets: { id: string; table_name: string; row_count: number; columns: Column[] }[];
}
export interface DocumentDetail extends DocumentItem { chunks: { chunk_index: number; page_number: number | null; text: string }[] }
export interface Dataset { table_name: string; row_count: number; columns: Column[]; filename: string }
export interface SystemInfo {
  engine: "full" | "fast";
  models: {
    reachable: boolean; ready: boolean; error: string; installed: { name: string; size: number; parameters: string }[];
    required: { name: string; role: string; installed: boolean }[];
  };
  reranker: { name: string; status: string }; database: string; web_search: string; limits: Limits; evidence_threshold: number;
  chunk_size: number; chunk_overlap: number; max_document_mb: number;
}
export interface Overview {
  total_requests: number; successful: number; avg_latency_ms: number; avg_tool_calls: number; avg_retries: number;
  total_tokens: number; estimated_cost_usd: number; llm_calls: number; status_distribution: Record<string, number>;
  source_distribution: Record<string, number>; retry_distribution: Record<string, number>;
  history: { run_id: string; question: string; created_at: string; status: RunStatus; duration_ms: number; tool_calls: number; retries: number }[];
}
export interface SystemScore {
  n: number; fully_correct: number; accuracy: number | null; multi_hop_accuracy: number | null; citation_precision: number | null;
  citation_coverage: number | null; retrieval_relevance: number | null; steps: number; tool_calls: number; retries: number;
  latency_ms: number; tokens: number; cost_usd: number;
  by_category: Record<string, { n: number; accuracy: number; latency_ms: number }>;
}
export interface Comparison { evaluation_id: string | null; created_at?: string; status?: string; skipped?: string[]; config?: { model: string }; systems: Partial<Record<System, SystemScore>> }
export interface EvaluationState {
  evaluation: { id: string; status: string; total: number; completed: number; skipped: string[]; error: string; created_at: string } | null;
  results: { question_id: string; question: string; category: string; system: System; status: string; run_id: string | null; accuracy: number;
    citation_precision: number | null; retrieval_relevance: number | null; latency_ms: number; tokens: number; retries: number }[];
}
