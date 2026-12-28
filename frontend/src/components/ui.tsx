import {
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import type { Severity } from "../lib/types";
import { Icon, type IconName, SEVERITY_ICON, Spinner } from "./icons";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "quiet" | "danger";
  busy?: boolean;
}

/** Stays focusable when unavailable, so that a screen reader can still find it. */
export function Button({ variant = "secondary", busy, disabled, onClick, className = "", children, ...rest }: ButtonProps) {
  const blocked = busy || disabled;
  return (
    <button
      type="button"
      {...rest}
      className={`button button-${variant} ${className}`}
      aria-disabled={disabled || undefined}
      aria-busy={busy || undefined}
      onClick={(event) => (blocked ? event.preventDefault() : onClick?.(event))}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  error?: string | null;
  help?: ReactNode;
  secret?: boolean;
}

export function Field({ label, error, help, secret, className = "", ...input }: FieldProps) {
  const id = useId();
  const ref = useRef<HTMLInputElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (error) ref.current?.focus();
  }, [error]);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="input-wrap">
        <input
          {...input}
          ref={ref}
          id={id}
          className={`input ${secret ? "input-reveal" : ""} ${className}`}
          type={secret ? (shown ? "text" : "password") : input.type}
          aria-invalid={error ? true : undefined}
          aria-describedby={`${id}-help ${id}-error`}
        />
        {secret && (
          <Button variant="quiet" className="reveal" aria-pressed={shown} aria-label={`Show ${label}`} onClick={() => setShown(!shown)}>
            {shown ? "Hide" : "Show"}
          </Button>
        )}
      </div>
      {help && <p className="small muted" id={`${id}-help`}>{help}</p>}
      <p className={error ? "field-error" : "sr-only"} id={`${id}-error`}>
        {error && <><Icon name="octagon" />{error}</>}
      </p>
    </div>
  );
}

const NOTICE_ICON: Record<string, IconName> = {
  neutral: "circle",
  warning: "triangle",
  danger: "octagon",
  success: "tick",
};

interface NoticeProps {
  tone: "neutral" | "warning" | "danger" | "success";
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}

export function Notice({ tone, title, children, action }: NoticeProps) {
  return (
    <div className={`notice notice-${tone}`} role={tone === "danger" ? "alert" : undefined}>
      <Icon name={NOTICE_ICON[tone]!} />
      <div className="notice-body">
        <p className="notice-title">{title}</p>
        {children}
      </div>
      {action}
    </div>
  );
}

const LABEL: Record<Severity, string> = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };

export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span className={`badge badge-${severity}`}>
      <Icon name={SEVERITY_ICON[severity]} />
      {LABEL[severity]}
    </span>
  );
}

export function Skeleton({ label, rows = 4 }: { label: string; rows?: number }) {
  return (
    <div role="status" aria-busy="true">
      <span className="sr-only">{label}</span>
      <div className="skeleton" aria-hidden="true">
        {Array.from({ length: rows }, (_, i) => <span key={i} />)}
      </div>
    </div>
  );
}

interface DialogProps {
  open: boolean;
  title: string;
  children: ReactNode;
  dismissLabel: string;
  confirm: ReactNode;
  busy?: boolean;
  onClose: () => void;
}

export function ConfirmDialog({ open, title, children, dismissLabel, confirm, busy, onClose }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) {
      element.showModal();
      // Not a button: pressing Enter straight away must not confirm anything.
      heading.current?.focus();
    } else if (!open && element.open) element.close();
  }, [open]);
  return (
    <dialog
      ref={dialog}
      className="dialog"
      aria-labelledby={id}
      onCancel={(event) => busy && event.preventDefault()}
      onClose={onClose}
    >
      <div className="stack">
        <h2 className="section-title" id={id} ref={heading} tabIndex={-1}>{title}</h2>
        {children}
        <div className="dialog-actions">
          <Button variant="quiet" disabled={busy} onClick={onClose}>{dismissLabel}</Button>
          {confirm}
        </div>
      </div>
    </dialog>
  );
}

const ToastContext = createContext<(message: string) => void>(() => {});
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ id: number; message: string } | null>(null);
  const [held, setHeld] = useState(false);
  const show = useCallback((message: string) => setToast({ id: Date.now(), message }), []);
  useEffect(() => {
    if (!toast || held) return;
    const timer = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(timer);
  }, [toast, held]);
  return (
    <ToastContext.Provider value={show}>
      {children}
      <div role="status">
        {toast && (
          <div
            key={toast.id}
            className="toast"
            onMouseEnter={() => setHeld(true)}
            onMouseLeave={() => setHeld(false)}
            onFocus={() => setHeld(true)}
            onBlur={() => setHeld(false)}
          >
            <Icon name="tick" />
            <span>{toast.message}</span>
            <Button variant="quiet" onClick={() => { setHeld(false); setToast(null); }}>Close</Button>
          </div>
        )}
      </div>
    </ToastContext.Provider>
  );
}

export function useTitle(title: string) {
  useEffect(() => {
    document.title = `${title} | pr-review`;
  }, [title]);
}
