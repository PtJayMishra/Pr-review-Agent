import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { queryClient } from "../lib/queries";
import type { Finding, Review } from "../lib/types";
import ReviewPage from "./ReviewPage";

const finding = (id: string, extra: Partial<Finding> = {}): Finding => ({
  id, agent: "bug", category: "edge_case", title: `Problem ${id}`, description: "What", explanation: "Because",
  path: "src/a.py", start_line: 4, end_line: 4, severity: "medium", confidence: 0.9, recommendation: "Fix it",
  impact: null, cwe: null, suggested_code: null, replaces_lines: false, evidence: "x", also_reported_by: [], ...extra,
});

const review = (extra: Partial<Review> = {}, failures: string[] = []): Review => ({
  review_id: "r1", pr_url: "https://github.com/acme/api/pull/4", pr: { owner: "acme", repo: "api", number: 4 },
  pr_title: "Add export", head_sha: "9f3c1abcdef", status: "awaiting_approval", created_at: "2026-01-01T00:00:00Z",
  report: {
    pr_title: "Add export", total: 2, severity_counts: { critical: 0, high: 1, medium: 1, low: 0 },
    findings: [finding("one", { severity: "high", agent: "security" }), finding("two")], rejected: [],
    quality: { score: 73, verdict: failures.length ? "Needs changes (incomplete review)" : "Needs changes", summary: "Fix it." },
    coverage: { files_changed: 1, files_reviewed: 1, skipped: [], failures },
  },
  decision: null, publish_result: null, error: null, progress: {}, ...extra,
});

let sent: { url: string; body: unknown }[] = [];
let current: Review;

function show(value: Review) {
  current = value;
  queryClient.setQueryData(["me"], { email: "a@b.co", github: { login: "mira", last4: "7Kq2", expires_at: null, updated_at: "2026-01-01T00:00:00Z" } });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/reviews/r1"]}>
        <Routes><Route path="/reviews/:id" element={<ReviewPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  sent = [];
  queryClient.clear();
  // jsdom has no modal dialogs.
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (init.method === "POST") {
      const body = JSON.parse(init.body as string) as { approved: boolean };
      sent.push({ url, body });
      current = { ...current, status: body.approved ? "published" : "rejected" };
    }
    return new Response(JSON.stringify(current), { status: 200 });
  });
});
afterEach(cleanup);

test("only ticked findings are submitted, after confirmation", async () => {
  show(review());
  await userEvent.click(await screen.findByLabelText('Post "Problem two"'));
  await userEvent.click(screen.getByRole("button", { name: "Submit 1 finding" }));
  expect(sent).toEqual([]);
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("Submit 1 finding to acme/api#4?");
  expect(dialog).toHaveTextContent("1 unticked finding will not be posted");
  await userEvent.click(within(dialog).getByRole("button", { name: "Submit 1 finding" }));
  expect(sent).toEqual([{ url: "/api/reviews/r1/decision", body: { approved: true, finding_ids: ["one"] } }]);
  expect(await screen.findByText("Posted to GitHub")).toBeVisible();
});

test("submitting nothing is not possible", async () => {
  show(review());
  for (const name of ["one", "two"]) await userEvent.click(await screen.findByLabelText(`Post "Problem ${name}"`));
  await userEvent.click(screen.getByRole("button", { name: "Submit 0 findings" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("cancelling rejects the review", async () => {
  show(review());
  await userEvent.click(await screen.findByRole("button", { name: "Cancel review" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel review" }));
  expect(sent).toEqual([{ url: "/api/reviews/r1/decision", body: { approved: false, finding_ids: null } }]);
  expect(await screen.findByText("Review cancelled")).toBeVisible();
});

test("an incomplete review never leads with the ordinary verdict", async () => {
  show(review({}, ["security agent could not review a.py: timeout"]));
  expect(await screen.findByRole("heading", { name: "Incomplete review" })).toBeVisible();
  expect(screen.getByText("at most")).toBeVisible();
  expect(screen.getByText("Security did not finish")).toBeVisible();
});

test("text from the model is never treated as HTML", async () => {
  const value = review();
  value.report!.findings = [finding("x", { title: "<img src=x onerror=alert(1)>" })];
  show(value);
  expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeVisible();
  expect(document.querySelector("img")).toBeNull();
});
