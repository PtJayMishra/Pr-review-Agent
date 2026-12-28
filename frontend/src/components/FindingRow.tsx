import { memo, useEffect, useRef, useState } from "react";
import { AGENT_LABEL } from "../lib/format";
import type { Finding } from "../lib/types";
import { Icon } from "./icons";
import { Button, SeverityBadge } from "./ui";

interface Props {
  finding: Finding;
  checked: boolean;
  open: boolean;
  editable: boolean;
  /** Shown instead of the checkbox once a decision has been made. */
  outcome?: string;
  onCheck: (id: string, checked: boolean) => void;
  onToggle: (id: string) => void;
}

export const FindingRow = memo(function FindingRow({ finding, checked, open, editable, outcome, onCheck, onToggle }: Props) {
  const range = finding.end_line > finding.start_line ? `${finding.start_line}-${finding.end_line}` : `${finding.start_line}`;
  const details = `details-${finding.id}`;
  return (
    <li className="finding" id={`finding-${finding.id}`}>
      <label className="check">
        <input
          type="checkbox"
          checked={checked}
          disabled={!editable}
          onChange={(event) => onCheck(finding.id, event.target.checked)}
        />
        <span className="sr-only">Post "{finding.title}"</span>
      </label>
      <div className="gutter" aria-hidden="true">{finding.start_line}</div>
      <div className="finding-main">
        <h3>
          <button type="button" className="finding-toggle" aria-expanded={open} aria-controls={details} onClick={() => onToggle(finding.id)}>
            <SeverityBadge severity={finding.severity} />
            <span className="finding-text">
              <span className="finding-title">{finding.title}</span>
              <span className="finding-path mono small subtle"><bdi>{finding.path}:{range}</bdi></span>
              {outcome ? <span className="small muted">{outcome}</span> : !checked && <span className="small muted">Will not be posted</span>}
            </span>
            <span className="chevron icon" data-open={open}><Icon name="chevron" /></span>
          </button>
        </h3>
        {/* Rendered only when opened, which keeps long reviews fast. */}
        <div id={details}>{open && <Details finding={finding} range={range} />}</div>
      </div>
    </li>
  );
});

function Details({ finding, range }: { finding: Finding; range: string }) {
  const confidence = finding.confidence >= 0.85 ? "High" : finding.confidence >= 0.65 ? "Medium" : "Low";
  return (
    <div className="finding-details">
      <p className="prose">{finding.description}</p>
      <dl className="stack">
        {finding.explanation && <div><dt>Why</dt><dd className="prose">{finding.explanation}</dd></div>}
        {finding.impact && <div><dt>Impact</dt><dd className="prose">{finding.impact}</dd></div>}
        {finding.recommendation && <div><dt>Fix</dt><dd className="prose">{finding.recommendation}</dd></div>}
      </dl>
      {finding.suggested_code !== null && <SuggestedCode finding={finding} code={finding.suggested_code} />}
      <p className="meta small muted">
        <span>{finding.category.replaceAll("_", " ")}</span>
        {finding.cwe && <span>{finding.cwe}</span>}
        <span>{confidence} confidence ({Math.round(finding.confidence * 100)}%)</span>
        {finding.also_reported_by.length > 0 && (
          <span>Also reported by {finding.also_reported_by.map((a) => AGENT_LABEL[a]).join(", ")}</span>
        )}
        <span className="mono prose">{finding.path}:{range}</span>
      </p>
    </div>
  );
}

function SuggestedCode({ finding, code }: { finding: Finding; code: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      timer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false); // not allowed by the browser; the code can still be selected
    }
  };
  // The quote is only the "before" side if it covers every line that would be replaced.
  const before = finding.evidence.split("\n");
  const isDiff = finding.replaces_lines && before.length === finding.end_line - finding.start_line + 1;
  const line = (text: string, kind: "removed" | "added", i: number) => (
    <span key={`${kind}${i}`} className={`code-line code-${kind}`}>
      <span aria-hidden="true">{kind === "removed" ? "− " : "+ "}</span>
      <span className="sr-only">{kind}: </span>
      {text}{"\n"}
    </span>
  );
  return (
    <div>
      <div className="code-head">
        <h4 className="section-title" style={{ fontSize: "0.9375rem", margin: 0 }}>Suggested code</h4>
        <Button variant="quiet" onClick={copy}>{copied ? "Copied" : "Copy"}</Button>
      </div>
      <pre className="code" tabIndex={0} aria-label="Suggested code">
        {isDiff
          ? [...before.map((t, i) => line(t, "removed", i)), ...code.split("\n").map((t, i) => line(t, "added", i))]
          : code.split("\n").map((text, i) => <span key={i} className="code-line">{text}{"\n"}</span>)}
      </pre>
    </div>
  );
}
