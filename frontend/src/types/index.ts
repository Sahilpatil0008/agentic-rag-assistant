/** Shared API types mirroring the backend Pydantic schemas. */

export interface TraceStep {
  step: number;
  node: string;
  action: string;
  status: "success" | "error" | "warning" | "running";
  detail?: string;
  duration_ms?: number;
  evidence_count?: number;
  grade?: number | null;
  retry_count?: number;
  timestamp?: string;
}

export interface Citation {
  id: string;
  source_type: string;
  source_name: string;
  source_ref: string;
  page_number?: number | null;
  snippet: string;
}

export interface RunMetrics {
  tokens: number;
  cost_usd: number;
  tool_calls: number;
  retries: number;
  duration_ms?: number;
}

export interface ResearchPlan {
  is_multi_hop?: boolean;
  rationale?: string;
  sub_questions?: Array<
    string | { question: string; source_preference?: string; expected_evidence?: string }
  >;
  [k: string]: unknown;
}

export interface Verification {
  verified: boolean;
  citations_found: number;
  valid_citations: number;
  unknown_citations: string[];
  evidence_coverage: number;
  note: string;
}

export interface ResearchResponse {
  run_id: string;
  session_id: string;
  status: string;
  answer: string;
  answer_markdown: string;
  confidence: number;
  coverage: number;
  citations: Citation[];
  trace: TraceStep[];
  plan: ResearchPlan;
  metrics: RunMetrics;
  llm_mode: string;
}

export interface StreamDoneEvent {
  type: "done";
  run_id: string;
  status: string;
  answer: string;
  verification?: Partial<Verification>;
  metrics: RunMetrics;
  evidence: Citation[];
  plan: ResearchPlan;
}

export interface DocumentItem {
  id: string;
  filename: string;
  file_type: string;
  status: string;
  chunk_count: number;
  error?: string;
}

export interface RunListItem {
  run_id: string;
  question: string;
  status: string;
  created_at: string;
  tokens: number;
  cost_usd: number;
  duration_ms: number;
}

export interface RunDetail {
  run_id: string;
  question: string;
  status: string;
  answer: string;
  confidence: number;
  coverage: number;
  trace: TraceStep[];
  plan: ResearchPlan;
  evidence: (Citation & { text: string; retrieval_score: number })[];
  metrics: RunMetrics;
}

export interface AnalyticsOverview {
  total_requests: number;
  successful: number;
  avg_latency_ms: number;
  avg_tool_calls: number;
  avg_retries: number;
  total_tokens: number;
  estimated_cost_usd: number;
  source_distribution: Record<string, number>;
}

export interface ComparisonSystem {
  accuracy: number;
  avg_latency_ms: number;
  avg_tokens: number;
  avg_cost_usd: number;
  n: number;
}
export type Comparison = Record<string, ComparisonSystem>;

export interface EvalResult {
  question_id: string;
  category: string;
  system: string;
  accuracy: number;
  citation_precision: number;
  citation_coverage: number;
  latency_ms: number;
  tokens: number;
  cost_usd: number;
  tool_calls: number;
  retries: number;
}

export interface HealthResponse {
  status: string;
  llm_mode: string;
  openai_configured: boolean;
  tavily_configured: boolean;
  database: string;
}
