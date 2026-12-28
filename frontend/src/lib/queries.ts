import { MutationCache, QueryCache, QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, type Credentials } from "./api";
import type { Account, Review, Status } from "./types";

// A 401 anywhere means the session has ended. Forgetting the account sends the user to log in.
function onError(error: unknown) {
  if (error instanceof ApiError && error.status === 401) queryClient.setQueryData(["me"], null);
}

export const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({ onError }),
  mutationCache: new MutationCache({ onError }),
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      // Only a missing connection or an overloaded server is worth another try.
      retry: (count, error) =>
        count < 2 && error instanceof ApiError && (error.status === 0 || error.status === 503),
    },
  },
});

export const isActive = (status: Status) => status === "running" || status === "publishing";

/** Switch user and drop everything the previous one had loaded. The "me" entry is updated and
 *  not removed, because removing it would disconnect the components that are showing it. */
function setAccount(client: QueryClient, account: Account | null) {
  client.setQueryData(["me"], account);
  client.removeQueries({ predicate: (query) => query.queryKey[0] !== "me" });
}

export function useAccount() {
  return useQuery<Account | null>({
    queryKey: ["me"],
    queryFn: () =>
      api.me().catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }),
    staleTime: 60_000,
  });
}

export function useSignIn(mode: "login" | "signup") {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Credentials) => (mode === "login" ? api.logIn(body) : api.signUp(body)),
    onSuccess: (account) => setAccount(client, account),
  });
}

export function useSignOut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.logOut,
    onSuccess: () => setAccount(client, null),
  });
}

export function useReviews() {
  return useQuery({
    queryKey: ["reviews"],
    queryFn: api.reviews,
    refetchInterval: (query) =>
      query.state.data?.some((review) => isActive(review.status)) ? 4_000 : false,
  });
}

export function useReview(id: string) {
  return useQuery({
    queryKey: ["review", id],
    queryFn: () => api.review(id),
    refetchInterval: (query) =>
      query.state.data && isActive(query.state.data.status) ? 1_500 : false,
  });
}

function useReviewMutation<V>(mutationFn: (variables: V) => Promise<Review>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (review) => {
      client.setQueryData(["review", review.review_id], review);
      void client.invalidateQueries({ queryKey: ["reviews"] });
    },
  });
}

export const useStartReview = () =>
  useReviewMutation((input: { url: string; force?: boolean }) => api.start(input.url, input.force));

export const useDecision = (id: string) =>
  useReviewMutation((input: { approved: boolean; findingIds: string[] | null }) =>
    api.decide(id, input.approved, input.findingIds),
  );

export const useResume = (id: string) => useReviewMutation(() => api.resume(id));

export function useSaveToken() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.saveToken,
    // Do not keep the token in the mutation cache after the form is gone.
    gcTime: 0,
    onSuccess: (github) =>
      client.setQueryData<Account | null>(["me"], (me) => (me ? { ...me, github } : me)),
  });
}

export function useDeleteToken() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.deleteToken,
    onSuccess: () =>
      client.setQueryData<Account | null>(["me"], (me) => (me ? { ...me, github: null } : me)),
  });
}
