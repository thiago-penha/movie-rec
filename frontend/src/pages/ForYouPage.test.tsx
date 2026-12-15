import { fireEvent, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import App from "../App.tsx";
import type { Recommendations } from "../api.ts";
import { setSession } from "../session.ts";
import { renderWithClient } from "../test/render.tsx";
import { ana, catalog, server } from "../test/server.ts";

function logIn() {
  setSession({ token: "token-for-ana", user: ana, expiresAt: Date.now() + 60_000 });
}

function answer(body: Recommendations) {
  server.use(http.get("*/rec/me/recommendations", () => HttpResponse.json(body)));
}

const item = (movie: (typeof catalog)[keyof typeof catalog], similarity = 0.9) => ({
  movie,
  score: similarity,
  similarity,
});

describe("For you page", () => {
  it("shows the taste list and one row per favourite", async () => {
    logIn();
    answer({
      results: [item(catalog.arrival, 0.21), item(catalog.aliens, 0.19)],
      because_you_liked: [
        { movie: catalog.interstellar, results: [item(catalog.arrival)] },
        { movie: catalog.alien, results: [item(catalog.aliens)] },
      ],
    });
    renderWithClient(<App />, { route: "/for-you" });

    const taste = await screen.findByRole("list", { name: "Recommended films" });
    expect(within(taste).getAllByRole("heading").map((h) => h.textContent)).toEqual(["Arrival", "Aliens"]);
    // A cosine to the centered taste vector (~0.2) is not shown as a "% similar" bar.
    expect(within(taste).queryByText(/% similar/)).not.toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Because you liked Interstellar" })).toBeInTheDocument();
    const row = screen.getByRole("list", { name: "Films similar to Alien" });
    expect(within(row).getByRole("heading", { name: "Aliens" })).toBeInTheDocument();
    expect(within(row).getByText("90% similar")).toBeInTheDocument();
  });

  it("explains a pick on demand, against the history or the row's film", async () => {
    logIn();
    answer({
      results: [item(catalog.arrival, 0.21)],
      because_you_liked: [{ movie: catalog.interstellar, results: [item(catalog.aliens)] }],
    });
    const asked: unknown[] = [];
    server.use(
      http.post("*/rec/explain", async ({ request }) => {
        const body = (await request.json()) as { movie_id: number };
        asked.push(body);
        if (body.movie_id === catalog.aliens.id) {
          return HttpResponse.json(
            { detail: "Daily limit of explanations reached.", code: "llm_quota_exceeded" },
            { status: 429 },
          );
        }
        return HttpResponse.json({ movie_id: body.movie_id, reason: "Quiet, cerebral sci-fi.", cached: false });
      }),
    );
    renderWithClient(<App />, { route: "/for-you" });

    const taste = await screen.findByRole("list", { name: "Recommended films" });
    fireEvent.click(within(taste).getByRole("button", { name: "Why?" }));
    expect(await within(taste).findByText("Quiet, cerebral sci-fi.")).toBeInTheDocument();

    const row = screen.getByRole("list", { name: "Films similar to Interstellar" });
    fireEvent.click(within(row).getByRole("button", { name: "Why?" }));
    expect(await within(row).findByText("Daily limit of explanations reached.")).toBeInTheDocument();
    // The taste list explains against the history (no seeds), a row against its film.
    expect(asked).toEqual([
      { movie_id: catalog.arrival.id, seed_ids: [] },
      { movie_id: catalog.aliens.id, seed_ids: [catalog.interstellar.id] },
    ]);
  });

  it("points to the import page while there is no history", async () => {
    logIn();
    answer({ results: [], because_you_liked: [] });
    renderWithClient(<App />, { route: "/for-you" });

    expect(await screen.findByText("No history yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Import from Letterboxd →" })).toHaveAttribute("href", "/import");
  });

  it("is linked from the header when logged in", () => {
    logIn();
    renderWithClient(<App />);

    expect(screen.getByRole("link", { name: "For you" })).toHaveAttribute("href", "/for-you");
  });
});
