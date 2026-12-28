import type { AgentName, PullRequest, Severity } from "./types";

export const AGENT_LABEL: Record<AgentName, string> = {
  bug: "Bug",
  security: "Security",
  style: "Style",
};

/** Must match _PENALTY in src/pr_review/review/report.py. */
export const PENALTY: Record<Severity, number> = { critical: 40, high: 20, medium: 7, low: 2 };

export const prName = (pr: PullRequest) => `${pr.owner}/${pr.repo}#${pr.number}`;

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function timeAgo(iso: string, now = Date.now()): string {
  const minutes = Math.floor((now - Date.parse(iso)) / 60_000);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h`;
  if (minutes < 7 * 24 * 60) return `${Math.floor(minutes / 1440)} d`;
  return formatDate(iso);
}

export const formatDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

/** GitHub sends "2026-12-29 18:30:00 UTC", which not every browser can parse. */
export function parseGitHubDate(value: string): Date | null {
  const iso = value.replace(/ UTC$/, "Z").replace(/ ([+-]\d{4})$/, "$1").replace(" ", "T");
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

export const isPullRequestUrl = (value: string) =>
  /^https:\/\/[^/\s]+\/[^/\s]+\/[^/\s]+\/pull\/[1-9]\d*(\/.*|\?.*|#.*)?$/.test(value.trim());

/** "100 − 40 − 2×7 = 46" */
export function sumText(counts: Record<Severity, number>, score: number): string {
  const terms = (Object.keys(PENALTY) as Severity[])
    .filter((s) => counts[s] > 0)
    .map((s) => (counts[s] > 1 ? `${counts[s]}×${PENALTY[s]}` : `${PENALTY[s]}`));
  return [100, ...terms].join(" − ") + ` = ${score}`;
}

export const deductions = (counts: Record<Severity, number>) =>
  (Object.keys(PENALTY) as Severity[]).reduce((sum, s) => sum + counts[s] * PENALTY[s], 0);
