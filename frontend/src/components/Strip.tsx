import { PENALTY, deductions } from "../lib/format";
import { SEVERITIES, type Finding, type Severity } from "../lib/types";

interface StripProps {
  score: number;
  counts: Record<Severity, number>;
  findings?: Finding[];
  partial?: boolean;
  animate?: boolean;
  mini?: boolean;
  onPick?: (id: string) => void;
}

/** The score as a bar of 100 units. Each finding cuts its penalty off the right-hand end. */
export function Strip({ score, counts, findings, partial, animate, mini, onPick }: StripProps) {
  const total = deductions(counts);
  const cuts = SEVERITIES.flatMap((severity) => {
    const own = findings?.filter((finding) => finding.severity === severity);
    return Array.from({ length: counts[severity] }, (_, i) => ({ severity, id: own?.[i]?.id }));
  });
  const label =
    `Score ${partial ? "at most " : ""}${score} of 100. ` +
    (total
      ? `Deductions: ${SEVERITIES.filter((s) => counts[s]).map((s) => `${counts[s]} ${s}`).join(", ")}.`
      : "No deductions.");
  return (
    <div
      className={`strip ${partial ? "strip-partial" : ""} ${animate ? "strip-animated" : ""} ${mini ? "strip-mini" : ""}`}
      {...(mini ? { "aria-hidden": true } : { role: "img", "aria-label": label })}
    >
      <div className="strip-cuts" style={{ width: `${100 - score}%` }}>
        {cuts.map(({ severity, id }, i) => (
          <div
            key={id ?? i}
            className={`strip-cut fill-${severity}`}
            style={{ flex: `${PENALTY[severity]} 1 0` }}
            onClick={id && onPick ? () => onPick(id) : undefined}
          >
            {!mini && severity === "critical" && total <= 100 && PENALTY[severity]}
          </div>
        ))}
      </div>
      <div className="strip-kept" style={{ transform: `scaleX(${score / 100})` }} />
    </div>
  );
}
