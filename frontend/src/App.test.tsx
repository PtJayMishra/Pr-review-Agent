import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { App } from "./App";
import { queryClient } from "./lib/queries";

test("logging out leaves the page and forgets the user's data", async () => {
  const answers: Record<string, unknown> = {
    "/api/auth/me": { email: "a@b.co", github: null },
    "/api/auth/config": { allow_signup: true },
    "/api/reviews": [],
  };
  vi.stubGlobal("fetch", async (url: string) =>
    url === "/api/auth/logout"
      ? new Response(null, { status: 204 })
      : new Response(JSON.stringify(answers[url]), { status: 200 }),
  );
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter><App /></MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByText(/No reviews yet/);
  await userEvent.click(screen.getByRole("button", { name: "Log out" }));
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeVisible();
  expect(queryClient.getQueryData(["reviews"])).toBeUndefined();
});
