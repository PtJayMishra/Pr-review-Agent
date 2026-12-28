export type Severity = "critical" | "high" | "medium" | "low";
export type AgentName = "bug" | "security" | "style";
export type Status =
  | "running"
  | "awaiting_approval"
  | "publishing"
  | "published"
  | "rejected"
  | "stale"
  | "interrupted"
  | "failed";

export const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];
export const AGENTS: AgentName[] = ["bug", "security", "style"];

export interface Finding {
  id: string;
  agent: AgentName;
  category: string;
  title: string;
  description: string;
  explanation: string;
  path: string;
  start_line: number;
  end_line: number;
  severity: Severity;
  confidence: number;
  recommendation: string;
  impact: string | null;
  cwe: string | null;
  suggested_code: string | null;
  replaces_lines: boolean;
  evidence: string;
  also_reported_by: AgentName[];
}

export interface Quality {
  score: number;
  verdict: string;
  summary: string;
}

export interface Report {
  pr_title: string;
  total: number;
  severity_counts: Record<Severity, number>;
  findings: Finding[];
  rejected: { agent: AgentName; path: string; line: number; title: string; reason: string }[];
  quality: Quality;
  coverage: {
    files_changed: number;
    files_reviewed: number;
    skipped: { path: string; reason: string }[];
    failures: string[];
  };
}

export interface PullRequest {
  owner: string;
  repo: string;
  number: number;
}

export interface Review {
  review_id: string;
  pr_url: string;
  pr: PullRequest;
  pr_title: string;
  head_sha: string;
  status: Status;
  created_at: string;
  report: Report | null;
  decision: { approved: boolean; finding_ids: string[] | null } | null;
  publish_result: {
    review_url: string | null;
    inline_comments: number;
    summary_only_findings: number;
    skipped_existing: number;
  } | null;
  error: string | null;
  progress: Record<string, "running" | "done" | "failed">;
}

export interface ReviewListItem {
  review_id: string;
  pr: PullRequest;
  pr_title: string;
  status: Status;
  created_at: string;
  total: number | null;
  severity_counts: Record<Severity, number> | null;
  quality: Quality | null;
}

/** What the server tells us about a saved token. The token itself never comes back. */
export interface StoredToken {
  login: string;
  last4: string;
  expires_at: string | null;
  updated_at: string;
}

export interface Account {
  email: string;
  github: StoredToken | null;
}
