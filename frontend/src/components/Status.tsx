import type { Status } from "../lib/types";
import { Icon, type IconName, Spinner } from "./icons";

const STATUS: Record<Status, { label: string; icon?: IconName; tone?: string }> = {
  running: { label: "Running" },
  awaiting_approval: { label: "Waiting for you", icon: "clock", tone: "accent" },
  publishing: { label: "Posting" },
  published: { label: "Posted", icon: "tick", tone: "success" },
  rejected: { label: "Cancelled", icon: "cross" },
  stale: { label: "Out of date", icon: "triangle" },
  interrupted: { label: "Paused", icon: "pause" },
  failed: { label: "Failed", icon: "octagon", tone: "danger" },
};

export function StatusLabel({ status, incomplete }: { status: Status; incomplete?: boolean }) {
  const { label, icon, tone } = STATUS[status];
  return (
    <span className={`status ${tone ? `status-${tone}` : ""}`}>
      {icon ? <Icon name={icon} /> : <Spinner />}
      {label}
      {incomplete && ", incomplete"}
    </span>
  );
}
