import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter } from "react-router";

export function renderWithClient(ui: ReactElement, { route = "/" }: { route?: string } = {}) {
  // A fresh client per test so cached results never leak between tests. Passed as a
  // wrapper (not around `ui`) so rerender() keeps the providers. MemoryRouter: routes
  // without a real browser URL, starting at `route`.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(ui, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  });
}
