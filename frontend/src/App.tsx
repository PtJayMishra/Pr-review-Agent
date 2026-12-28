import { Component, type ReactNode, Suspense, lazy, useEffect, useRef } from "react";
import { Link, NavLink, Navigate, Outlet, Route, Routes, useLocation } from "react-router";
import { Button, Notice, Skeleton } from "./components/ui";
import { useAccount, useSignOut } from "./lib/queries";

// Each page is its own download, fetched when first visited.
const AuthPage = lazy(() => import("./pages/AuthPage"));
const DashboardPage = lazy(() => import("./pages/DashboardPage"));
const ReviewPage = lazy(() => import("./pages/ReviewPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));

export function App() {
  return (
    <LoadBoundary>
      <Suspense fallback={<main className="page"><Skeleton label="Loading page" /></main>}>
        <Routes>
          <Route path="/login" element={<AuthPage key="login" mode="login" />} />
          <Route path="/signup" element={<AuthPage key="signup" mode="signup" />} />
          <Route element={<SignedIn />}>
            <Route index element={<DashboardPage />} />
            <Route path="/reviews/:id" element={<ReviewPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </Suspense>
    </LoadBoundary>
  );
}

function SignedIn() {
  const account = useAccount();
  const location = useLocation();
  const wasSignedIn = useRef(false);
  useEffect(() => {
    if (account.data) wasSignedIn.current = true;
  }, [account.data]);

  if (account.isPending) return <main className="page"><Skeleton label="Loading account" /></main>;
  if (account.isError) {
    return (
      <main className="page">
        <Notice tone="danger" title="The app could not load" action={<Button onClick={() => account.refetch()}>Try again</Button>}>
          <p>{account.error.message}</p>
        </Notice>
      </main>
    );
  }
  if (!account.data) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: location.pathname + location.search, expired: wasSignedIn.current }}
      />
    );
  }
  return (
    <>
      <Header />
      <Suspense fallback={<main className="page"><Skeleton label="Loading page" /></main>}>
        <Outlet />
      </Suspense>
    </>
  );
}

function Header() {
  const signOut = useSignOut();
  return (
    <header className="header">
      <nav className="header-inner" aria-label="Main">
        <Link className="wordmark" to="/">pr-review</Link>
        <NavLink className="nav-link" to="/settings">Settings</NavLink>
        <Button variant="quiet" busy={signOut.isPending} onClick={() => signOut.mutate()}>Log out</Button>
      </nav>
    </header>
  );
}

function NotFound() {
  return (
    <main className="page">
      <div className="stack">
        <h1 className="page-title">There is no page at this address</h1>
        <p><Link to="/">Go to your reviews</Link></p>
      </div>
    </main>
  );
}

/** A page file can fail to download, for example after the server was updated. */
class LoadBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="page">
        <Notice tone="danger" title="This page stopped working" action={<Button onClick={() => window.location.reload()}>Reload</Button>}>
          <p>Reload to get the current version. Running reviews are not affected.</p>
        </Notice>
      </main>
    );
  }
}
