import { QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

export const SEVERITIES = ["critical", "high", "medium", "low", "info"] as const;
export type Severity = (typeof SEVERITIES)[number];
export type Counts = Record<Severity, number>;
export const ROLES = ["viewer", "analyst", "reviewer", "admin"] as const;
export type Role = (typeof ROLES)[number];
export type ScanStatus = "queued" | "running" | "completed" | "partial" | "failed";
export type JobStatus = "queued" | "running" | "done" | "failed";
export type FixStatus =
  | "generating" | "blocked" | "failed" | "proposed" | "approved" | "rejected"
  | "applied" | "verified" | "unresolved" | "regressed";

export interface User { id: string; email: string; role: Role; is_active: boolean; created_at: string }
export interface Scan {
  id: string; project_id: string; project_name: string; snapshot_id: string; snapshot_kind: "original" | "working";
  status: ScanStatus; error: string | null; created_at: string; started_at: string | null; finished_at: string | null;
  ai_review_status: JobStatus | null; ai_review_error: string | null; severity_counts: Counts;
}
export interface ToolRun {
  tool: string; version: string; ok: boolean; finding_count: number; duration_ms: number; error: string | null;
}
export interface Issue {
  id: string; scan_id: string; control_id: string | null; title: string; severity: Severity; category: string;
  file_path: string; resource: string; start_line: number; end_line: number; tools: string[];
}
export interface ScanDetail extends Scan { is_current: boolean; tool_runs: ToolRun[]; issues: Issue[] }
export interface Snapshot {
  id: string; kind: "original" | "working"; parent_id: string | null; created_at: string; has_comparison: boolean;
}
export interface Project {
  id: string; name: string; description: string; created_at: string; current_snapshot_id: string | null;
  latest_scan: Scan | null;
}
export interface ProjectDetail extends Project { snapshots: Snapshot[]; scans: Scan[] }
export interface SourceFile { path: string; size: number; sha256: string; content: string }
export interface Finding {
  tool: string; rule_id: string; title: string; description: string; severity: Severity; start_line: number;
  end_line: number; guideline_url: string | null; is_mock: boolean;
}
export interface Source { title: string; source_url: string }
export interface Analysis {
  id: string; status: JobStatus; provider: string; model: string; is_mock: boolean; sources: Source[];
  input_tokens: number; output_tokens: number; error: string | null; created_at: string;
  result: {
    explanation: string; attack_scenario: string; impact: string; recommendation: string;
    exploitability: "low" | "medium" | "high"; assessment: "confirmed" | "likely_false_positive" | "needs_context";
    assessment_reason: string;
  } | null;
}
export interface Fix {
  id: string; project_id: string; project_name: string; scan_id: string; status: FixStatus; provider: string;
  model: string; is_mock: boolean; summary: string; error: string | null; created_at: string; requested_by: string;
  reviewed_by: string | null; reviewed_at: string | null; applied_snapshot_id: string | null; issues: Issue[];
}
export interface FixDetail extends Fix {
  rationale: string; side_effects: string; diff: string; diff_sha256: string | null; guardrail_errors: string[];
  sources: Source[]; review_note: string; input_tokens: number; output_tokens: number;
  verification: {
    scan_id: string; fixed: string[]; not_fixed: string[]; unverified: string[]; tools: string[];
    regressions: { title: string; severity: Severity; resource: string }[];
  } | null;
}
export interface IssueDetail extends Issue {
  project_id: string; project_name: string; is_current: boolean; code: { start_line: number; lines: string[] };
  findings: Finding[]; analyses: Analysis[]; remediations: Fix[];
}
export interface ComparedIssue {
  issue_id: string; title: string; severity: Severity; file_path: string; resource: string; tools: string[];
}
export interface Comparison {
  project_id: string; project_name: string; baseline_scan_id: string; scan_id: string; before: Counts; after: Counts;
  fixed: ComparedIssue[]; unresolved: ComparedIssue[]; regressions: ComparedIssue[]; minor: ComparedIssue[];
  unverified: ComparedIssue[]; diff: string;
}
export type Interval = [number, number] | null;
export interface Metrics {
  tp: number; fp: number; fn: number; tn: number; precision: number | null; recall: number | null; f1: number | null;
  false_positive_rate: number | null; precision_ci: Interval; recall_ci: Interval; false_positive_rate_ci: Interval;
  outside_labels: number;
}
export interface RepairRow {
  case: string; resource: string; control: string; outcome: string; detail: string; diff?: string; new_minor?: string[];
}
export interface EvaluationResults {
  detectors: Record<string, Metrics>;
  by_control: { control: string; units: number; detectors: Record<string, { tp: number; fp: number; fn: number; tn: number }> }[];
  repair: {
    attempted: number; declined: number; errored: number; blocked: number; applied: number; verified: number;
    regressed: number; not_verifiable: number; verified_repair_rate: number | null; verified_repair_rate_ci: Interval;
    security_regression_rate: number | null; security_regression_rate_ci: Interval; rows: RepairRow[];
  } | null;
  detection_errors: { case: string; error: string }[];
  tool_versions: Record<string, string>;
}
export interface Evaluation {
  id: string; status: JobStatus; provider: string | null; model: string | null; is_mock: boolean; include_ai: boolean;
  dataset: { name?: string; sha256?: string; cases?: number; units?: number; vulnerable?: number };
  progress: { stage?: string; done?: number; total?: number }; error: string | null; created_at: string;
  finished_at: string | null;
}
export interface EvaluationDetail extends Evaluation { results: EvaluationResults | null }
export interface AuditEntry {
  id: number; created_at: string; actor: string; action: string; entity_type: string; entity_id: string;
  project_id: string | null; detail: Record<string, unknown>; hash: string;
}
export interface Overview {
  projects: number; scans: number; open_issues: Counts; by_category: { category: string; count: number }[];
  by_tool: { tool: string; count: number }[]; remediations: Partial<Record<FixStatus, number>>; recent_scans: Scan[];
  projects_at_risk: { project_id: string; name: string; severity_counts: Counts }[];
}
export interface System {
  environment: string; llm_provider: string; llm_is_mock: boolean; llm_tokens_last_day: number;
  llm_daily_token_limit: number; storage_backend: string; aws_region: string; require_four_eyes: boolean;
  queued_jobs: Record<string, number>;
  workers: { queue: "scan" | "ai"; online: boolean; seen_at: string | null; info: Record<string, unknown> }[];
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

function describeError(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d: { loc?: string[]; msg?: string }) => `${d.loc?.at(-1) ?? "Input"}: ${d.msg ?? "is not valid"}`).join(" ");
  }
  if (status === 413) return "The upload is larger than the allowed size.";
  if (status >= 500) return "The server could not complete the request. Try again, then check the API logs.";
  return `The request was refused (${status}).`;
}

export const API = "/api/v1";

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "X-Requested-With": "cloudguard" };
  if (body !== undefined && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(API + path, {
      method,
      headers,
      credentials: "same-origin",
      body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "The server cannot be reached. Check your connection and try again.");
  }
  const payload: unknown = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, describeError(response.status, payload));
  return payload as T;
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 5_000, retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status < 500 && error.status > 0) },
  },
});

/** Read an endpoint. `poll` decides from the latest data whether to ask again in two seconds. */
export function useGet<T>(path: string, options: { poll?: (data: T) => boolean; enabled?: boolean } = {}) {
  return useQuery<T, ApiError>({
    queryKey: [path],
    queryFn: () => request<T>("GET", path),
    enabled: options.enabled,
    refetchInterval: (query) => (query.state.data !== undefined && options.poll?.(query.state.data) ? 2_000 : false),
  });
}

/** Change something, then refresh everything on screen. */
export function useSend<T = unknown, B = void>(method: string, path: string | ((body: B) => string)) {
  const client = useQueryClient();
  return useMutation<T, ApiError, B>({
    mutationFn: (body) => request<T>(method, typeof path === "string" ? path : path(body), body ?? undefined),
    onSuccess: () => client.invalidateQueries(),
  });
}

export const useMe = () => useGet<User>("/auth/me");
export const useSystem = () => useGet<System>("/system");
/** True if the signed-in person has at least this role. */
export function useCan(role: Role): boolean {
  const me = useMe().data;
  return me !== undefined && ROLES.indexOf(me.role) >= ROLES.indexOf(role);
}

export const isPending = (status: string | null | undefined) =>
  status === "queued" || status === "running" || status === "generating" || status === "applied";
