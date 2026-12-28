import type { Account, Review, ReviewListItem, StoredToken } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers: {
        // The server refuses changes without this header, which other sites cannot send.
        "X-Requested-With": "pr-review",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The server can't be reached. Check that it is running, then try again.", 0);
  }
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new ApiError(
      typeof detail === "string" ? detail : `The server answered with an error (${response.status}).`,
      response.status,
    );
  }
  return data as T;
}

export interface Credentials {
  email: string;
  password: string;
}

export const api = {
  config: () => request<{ allow_signup: boolean }>("GET", "/auth/config"),
  me: () => request<Account>("GET", "/auth/me"),
  logIn: (body: Credentials) => request<Account>("POST", "/auth/login", body),
  signUp: (body: Credentials) => request<Account>("POST", "/auth/signup", body),
  logOut: () => request<void>("POST", "/auth/logout"),
  saveToken: (token: string) => request<StoredToken>("PUT", "/vault/github", { token }),
  deleteToken: () => request<void>("DELETE", "/vault/github"),
  reviews: () => request<ReviewListItem[]>("GET", "/reviews"),
  review: (id: string) => request<Review>("GET", `/reviews/${encodeURIComponent(id)}`),
  start: (pr_url: string, force = false) => request<Review>("POST", "/reviews", { pr_url, force }),
  resume: (id: string) => request<Review>("POST", `/reviews/${encodeURIComponent(id)}/resume`),
  decide: (id: string, approved: boolean, finding_ids: string[] | null) =>
    request<Review>("POST", `/reviews/${encodeURIComponent(id)}/decision`, {
      approved,
      finding_ids,
    }),
};
