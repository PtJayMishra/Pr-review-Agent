import { type FormEvent, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useLocation } from "react-router";
import { Strip } from "../components/Strip";
import { Button, Field, Notice, SeverityBadge, useTitle } from "../components/ui";
import { api } from "../lib/api";
import { useAccount, useSignIn } from "../lib/queries";

const EXAMPLE = { critical: 0, high: 1, medium: 1, low: 1 };

export default function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const signUp = mode === "signup";
  useTitle(signUp ? "Create an account" : "Log in");
  const state = useLocation().state as { from?: string; expired?: boolean } | null;
  const account = useAccount();
  const signIn = useSignIn(mode);
  const config = useQuery({ queryKey: ["config"], queryFn: api.config, enabled: !account.data });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});

  if (account.data) return <Navigate to={state?.from ?? "/"} replace />;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (signIn.isPending) return;
    const found: typeof errors = {};
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) found.email = "Enter an email address like name@example.com";
    else if (!password) found.password = "Enter your password";
    else if (signUp && password.length < 10) found.password = "Use at least 10 characters";
    setErrors(found);
    if (!found.email && !found.password) signIn.mutate({ email: email.trim(), password });
  };

  return (
    <div className="auth">
      <span className="wordmark">pr-review</span>
      <main className="auth-body">
        <form className="auth-form" onSubmit={submit} noValidate>
          <h1 className="page-title">{signUp ? "Create an account" : "Log in"}</h1>
          {state?.expired && !signIn.isError && (
            <Notice tone="neutral" title="You were logged out"><p>Log in to continue.</p></Notice>
          )}
          {signIn.isError && <Notice tone="danger" title={signUp ? "The account was not created" : "You are not logged in"}><p>{signIn.error.message}</p></Notice>}
          {config.isError && !signIn.isError && <Notice tone="danger" title="The server is not ready"><p>{config.error.message}</p></Notice>}
          <Field
            label="Email" type="email" autoComplete="username" autoFocus value={email} error={errors.email}
            readOnly={signIn.isPending}
            onChange={(e) => { setEmail(e.target.value); setErrors({}); }}
          />
          <Field
            label="Password" secret autoComplete={signUp ? "new-password" : "current-password"} value={password}
            error={errors.password} readOnly={signIn.isPending} maxLength={200}
            help={signUp ? "At least 10 characters. A short sentence works well." : undefined}
            onChange={(e) => { setPassword(e.target.value); setErrors({}); }}
          />
          <Button type="submit" variant="primary" busy={signIn.isPending}>
            {signUp ? (signIn.isPending ? "Creating account" : "Create account") : signIn.isPending ? "Logging in" : "Log in"}
          </Button>
          {signUp ? (
            <p>Already have an account? <Link to="/login" state={state}>Log in</Link></p>
          ) : (
            config.data?.allow_signup && <p>New here? <Link to="/signup" state={state}>Create an account</Link></p>
          )}
        </form>
        <div className="example" aria-hidden="true">
          <p className="muted small">Example review</p>
          <div className="verdict-head">
            <p className="verdict-words">Needs changes</p>
            <p className="verdict-score">71 <span>/ 100</span></p>
          </div>
          <Strip score={71} counts={EXAMPLE} />
          <p className="sum muted">100 − 20 − 7 − 2 = 71</p>
          <div className="example-row"><SeverityBadge severity="high" /><span>Token compared with ==, which leaks timing</span></div>
          <div className="example-row"><SeverityBadge severity="medium" /><span>Empty list raises ZeroDivisionError</span></div>
          <div className="example-row"><SeverityBadge severity="low" /><span>Name does not say what the function returns</span></div>
        </div>
      </main>
    </div>
  );
}
