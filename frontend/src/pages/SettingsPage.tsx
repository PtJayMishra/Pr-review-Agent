import { type FormEvent, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { Button, ConfirmDialog, Field, Notice, useTitle, useToast } from "../components/ui";
import { formatDate, parseGitHubDate } from "../lib/format";
import { useAccount, useDeleteToken, useSaveToken } from "../lib/queries";
import type { StoredToken } from "../lib/types";

export default function SettingsPage() {
  useTitle("Settings");
  const account = useAccount().data;
  const [replacing, setReplacing] = useState(false);
  const github = account?.github;
  return (
    <main className="page page-narrow">
      <h1 className="page-title">Settings</h1>
      <section className="stack">
        <div>
          <h2 className="section-title">GitHub token</h2>
          <p className="muted prose">
            Used to read pull requests and post the findings you submit. It is encrypted on the server and never sent back
            to a browser.
          </p>
        </div>
        {github && !replacing
          ? <SavedToken token={github} onReplace={() => setReplacing(true)} />
          : <TokenForm canKeep={Boolean(github)} onDone={() => setReplacing(false)} />}
      </section>
      <Appearance />
      <section>
        <h2 className="section-title">Account</h2>
        <p className="muted">Logged in as {account?.email}</p>
      </section>
    </main>
  );
}

function SavedToken({ token, onReplace }: { token: StoredToken; onReplace: () => void }) {
  const [asking, setAsking] = useState(false);
  const remove = useDeleteToken();
  const toast = useToast();
  const expires = token.expires_at ? parseGitHubDate(token.expires_at) : null;
  const expired = expires !== null && expires.getTime() < Date.now();
  return (
    <>
      {expired && <Notice tone="danger" title="This token has expired"><p>Create a new one on GitHub, then replace it here.</p></Notice>}
      <div className="token-row">
        <div className="token-info">
          <p><strong>{token.login}</strong> <span className="mono muted">ending in {token.last4}</span></p>
          <p className="small muted">
            Saved {formatDate(token.updated_at)}
            {expires && !expired && `, expires ${formatDate(expires.toISOString())}`}
          </p>
        </div>
        <div className="actions">
          <Button onClick={onReplace}>Replace token</Button>
          <Button variant="quiet" onClick={() => setAsking(true)}>Delete token</Button>
        </div>
      </div>
      <ConfirmDialog
        open={asking} busy={remove.isPending} onClose={() => setAsking(false)}
        title={`Delete the token ending in ${token.last4}?`} dismissLabel="Keep token"
        confirm={
          <Button variant="danger" busy={remove.isPending} onClick={() => remove.mutate(undefined, { onSuccess: () => toast("Token deleted.") })}>
            {remove.isPending ? "Deleting" : "Delete token"}
          </Button>
        }
      >
        <p>You cannot start or submit reviews until you add another. The token stays valid on GitHub until you revoke it there.</p>
        {remove.isError && <Notice tone="danger" title="The token was not deleted"><p>{remove.error.message}</p></Notice>}
      </ConfirmDialog>
    </>
  );
}

function TokenForm({ canKeep, onDone }: { canKeep: boolean; onDone: () => void }) {
  const [token, setToken] = useState("");
  const [missing, setMissing] = useState(false);
  const save = useSaveToken();
  const toast = useToast();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return;
    if (!token.trim()) return setMissing(true);
    save.mutate(token.trim(), {
      onSuccess: (stored) => {
        setToken("");
        toast(`Token saved for ${stored.login}.`);
        const url = params.get("url");
        if (url) void navigate(`/?url=${encodeURIComponent(url)}`);
        else onDone();
      },
    });
  };
  return (
    <form className="stack" onSubmit={submit} noValidate>
      <Field
        label="GitHub token" secret className="mono" autoComplete="off" spellCheck={false} autoCapitalize="off"
        value={token} readOnly={save.isPending}
        error={missing ? "Paste a token first" : save.isError ? save.error.message : null}
        onChange={(e) => { setToken(e.target.value); setMissing(false); save.reset(); }}
        help={
          <>
            Use a fine-grained token limited to the repositories you want reviewed, with read access to contents and read and
            write access to pull requests.{" "}
            <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noreferrer">Create a token on GitHub</a>
          </>
        }
      />
      <div className="actions">
        <Button type="submit" variant="primary" busy={save.isPending}>{save.isPending ? "Checking with GitHub" : "Save token"}</Button>
        {canKeep && <Button variant="quiet" disabled={save.isPending} onClick={onDone}>Keep current token</Button>}
      </div>
    </form>
  );
}

type Theme = "system" | "light" | "dark";

function Appearance() {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem("theme") as Theme | null) ?? "system");
  const choose = (next: Theme) => {
    setTheme(next);
    if (next === "system") localStorage.removeItem("theme");
    else localStorage.setItem("theme", next);
    const dark = next === "dark" || (next === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  };
  return (
    <fieldset>
      <legend className="section-title">Appearance</legend>
      <div className="radios">
        {(["system", "light", "dark"] as const).map((value) => (
          <label key={value}>
            <input type="radio" name="theme" checked={theme === value} onChange={() => choose(value)} />
            {{ system: "System", light: "Light", dark: "Dark" }[value]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
