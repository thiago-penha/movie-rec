import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import { renderWithClient } from "../test/render.tsx";
import { handlers, server } from "../test/server.ts";
import { SimilarFinder } from "./SimilarFinder.tsx";

async function pick(title: string) {
  fireEvent.change(screen.getByRole("combobox"), { target: { value: title.slice(0, 5) } });
  // Exact text: "Alien" must not pick "Aliens". The event bubbles up to the option.
  fireEvent.mouseDown(await screen.findByText(title, { selector: "li span" }));
}

function resultTitles(): string[] {
  const grid = screen.getByRole("list", { name: "Similar movies" });
  return within(grid)
    .getAllByRole("heading")
    .map((heading) => heading.textContent ?? "");
}

describe("SimilarFinder", () => {
  it("finds movies similar to two seeds, and removing a chip updates the results", async () => {
    renderWithClient(<SimilarFinder />);

    await pick("Interstellar");
    await pick("Alien");
    fireEvent.click(screen.getByRole("button", { name: "Find similar" }));

    await waitFor(() => expect(resultTitles()).toEqual(["Arrival", "Aliens"]));
    expect(screen.getAllByText("90% similar")).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Remove Alien" }));

    await waitFor(() => expect(resultTitles()).toEqual(["Arrival"]));
  });

  it("sends the filters set when the button is pressed", async () => {
    let body: unknown;
    server.use(
      http.post("*/rec/similar", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ results: [] });
      }),
    );
    renderWithClient(<SimilarFinder />);

    await pick("Interstellar");
    // Filters are folded away until asked for.
    expect(screen.getByLabelText("Max runtime (min)")).not.toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.change(screen.getByLabelText("Max runtime (min)"), { target: { value: "120" } });
    fireEvent.change(screen.getByLabelText("From year"), { target: { value: "1990" } });
    fireEvent.click(screen.getByRole("button", { name: "Find similar" }));

    expect(await screen.findByText(/No similar movies match these filters/)).toBeInTheDocument();
    // The Filters button shows how many are set.
    expect(screen.getByRole("button", { name: /Filters/ })).toHaveTextContent("2");
    expect(body).toEqual({ movie_ids: [1], k: 20, filters: { max_runtime_min: 120, min_year: 1990 } });
  });

  it("shows a friendly error when the network fails, and retries", async () => {
    server.use(http.post("*/rec/similar", () => HttpResponse.error()));
    renderWithClient(<SimilarFinder />);

    await pick("Interstellar");
    fireEvent.click(screen.getByRole("button", { name: "Find similar" }));

    // The query retries once (~1 s) before giving up, so wait longer than the default.
    const alert = await screen.findByRole("alert", {}, { timeout: 3000 });
    expect(alert).toHaveTextContent("Could not reach the recommender");

    server.use(...handlers); // the network is back
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(resultTitles()).toEqual(["Arrival"]));
  });
});
