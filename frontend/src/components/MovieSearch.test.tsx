import { fireEvent, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";

import { renderWithClient } from "../test/render.tsx";
import { server } from "../test/server.ts";
import { MovieSearch } from "./MovieSearch.tsx";

describe("MovieSearch", () => {
  it("shows matching movies after typing", async () => {
    renderWithClient(<MovieSearch onSelect={() => {}} excludeIds={[]} />);

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "inter" } });

    expect(await screen.findByRole("option", { name: /Interstellar/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Interview with the Vampire/ })).toBeInTheDocument();
  });

  it("does not search for a single letter", async () => {
    let requests = 0;
    server.use(
      http.get("*/api/movies/search", () => {
        requests += 1;
        return HttpResponse.json([]);
      }),
    );
    renderWithClient(<MovieSearch onSelect={() => {}} excludeIds={[]} />);

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "i" } });
    await new Promise((resolve) => setTimeout(resolve, 400)); // longer than the debounce

    expect(requests).toBe(0);
  });

  it("selects with the mouse or the keyboard and hides selected movies", async () => {
    const onSelect = vi.fn();
    const { rerender } = renderWithClient(<MovieSearch onSelect={onSelect} excludeIds={[]} />);
    const input = screen.getByRole("combobox");

    fireEvent.change(input, { target: { value: "inter" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /Interstellar/ }));
    expect(onSelect).toHaveBeenLastCalledWith(expect.objectContaining({ title: "Interstellar" }));
    expect(input).toHaveValue("");

    rerender(<MovieSearch onSelect={onSelect} excludeIds={[1]} />);
    fireEvent.change(input, { target: { value: "inter" } });
    await screen.findByRole("option", { name: /Interview/ });
    expect(screen.queryByRole("option", { name: /Interstellar/ })).not.toBeInTheDocument();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSelect).toHaveBeenLastCalledWith(expect.objectContaining({ title: "Interview with the Vampire" }));
  });

  it("says so when the search fails", async () => {
    server.use(http.get("*/api/movies/search", () => HttpResponse.error()));
    renderWithClient(<MovieSearch onSelect={() => {}} excludeIds={[]} />);

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "inter" } });

    expect(await screen.findByText("Search is unavailable right now.")).toBeInTheDocument();
  });
});
