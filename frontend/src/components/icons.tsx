import type { Severity } from "../lib/types";

const PATHS = {
  octagon: "M5.2 1.5h5.6l3.7 3.7v5.6l-3.7 3.7H5.2l-3.7-3.7V5.2zM8 4.8v3.8M8 11v.2",
  triangle: "M8 1.8 14.7 13.8H1.3zM8 6v3.6M8 11.6v.2",
  diamond: "M8 1.5 14.5 8 8 14.5 1.5 8z",
  circle: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2z",
  tick: "M2.8 8.6 6.2 12l7-8",
  cross: "M4 4l8 8M12 4l-8 8",
  chevron: "M3.5 6 8 10.5 12.5 6",
  clock: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2zM8 4.8V8l2.2 1.6",
  pause: "M5.5 3.5v9M10.5 3.5v9",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className = "" }: { name: IconName; className?: string }) {
  return (
    <svg
      className={`icon ${className}`}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Spinner() {
  return (
    <svg className="icon spinner" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <circle cx="8" cy="8" r="6" opacity=".3" />
      <path d="M8 2a6 6 0 0 1 6 6" strokeLinecap="round" />
    </svg>
  );
}

export const SEVERITY_ICON: Record<Severity, IconName> = {
  critical: "octagon",
  high: "triangle",
  medium: "diamond",
  low: "circle",
};
