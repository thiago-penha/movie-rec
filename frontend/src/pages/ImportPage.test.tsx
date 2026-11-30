import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";

import App from "../App.tsx";
import type { HistoryEntry, ImportStatus } from "../api.ts";
import { RETRY_POLL_MS } from "./ImportPage.tsx";
import { setSession } from "../session.ts";
import { renderWithClient } from "../test/render.tsx";
import { ana, server } from "../test/server.ts";

function logIn() {
  setSession({ token: "token-for-ana", user: ana, expiresAt: Date.now() + 60_000 });
}

function status(overrides: Partial<ImportStatus>): ImportStatus {
  return {
    id: "imp-1",
    status: "done",
    total_entries: 3,
    matched_entries: 3,
    error: null,
    unmatched: [],
    ...overrides,
  };
}

function chooseFile(name = "letterboxd-export.zip") {
  const file = new File(["zip bytes"], name, { type: "application/zip" });
  fireEvent.change(screen.getByLabelText("Letterboxd export file"), { target: { files: [file] } });
}

const entry = (name: string, extra: Partial<HistoryEntry> = {}): HistoryEntry => ({
  name,
  year: 2014,
  rating: 5,
  liked: false,
  watched: true,
  in_watchlist: false,
  watched_date: null,
  match_status: "matched",
  movie: null,
  ...extra,
});

describe("importing from Letterboxd", () => {
  it("uploads the export, polls until matching is done and lists what was not found", async () => {
    logIn();
    let contentType: string | null = null;
    const answers = [
      status({ status: "matching", matched_entries: 1 }),
      status({
        matched_entries: 2,
        unmatched: [{ name: "Some Fan Edit", year: 2020, status: "ambiguous" }],
      }),
    ];
    server.use(
      http.post("*/api/letterboxd/imports", ({ request }) => {
        // The body is not read here: jsdom's File is not a Node Blob, so parsing the
        // multipart body fails in tests only. The browser check covers the real upload.
        contentType = request.headers.get("content-type");
        return HttpResponse.json({ import_id: "imp-1" }, { status: 202 });
      }),
      http.get("*/api/letterboxd/imports/imp-1", () => HttpResponse.json(answers.shift() ?? status({}))),
    );
    renderWithClient(<App />, { route: "/import" });

    chooseFile();

    expect(await screen.findByText("Matching your films: 1 of 3")).toBeInTheDocument();
    expect(screen.queryByText("Your history is ready")).not.toBeInTheDocument(); // not yet
    // The next poll comes POLL_MS (2 s) later.
    expect(
      await screen.findByText("Done: 2 of 3 films matched", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(contentType).toMatch(/^multipart\/form-data; boundary=/);
    expect(screen.getByRole("progressbar", { name: "Films matched" })).toHaveAttribute(
      "aria-valuenow",
      "2",
    );
    // A confirmation with the next step, so the finished page does not look stuck.
    expect(screen.getByText("Your history is ready")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See films for you →" })).toHaveAttribute("href", "/for-you");
    expect(screen.getByText("1 films not found in our catalog")).toBeInTheDocument();
    expect(screen.getByText(/several possible matches/)).toBeInTheDocument();
  });

  it("keeps polling after a failure, because the worker retries it", async () => {
    // Fake timers that still advance on their own: msw and React need real time to pass,
    // while advanceTimersByTime skips the 30 s wait between retry polls.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      logIn();
      const answers = [
        status({ status: "failed", matched_entries: 0, error: "Matching failed; retrying in a few minutes." }),
      ];
      server.use(
        http.post("*/api/letterboxd/imports", () => HttpResponse.json({ import_id: "imp-1" }, { status: 202 })),
        http.get("*/api/letterboxd/imports/imp-1", () => HttpResponse.json(answers.shift() ?? status({}))),
      );
      renderWithClient(<App />, { route: "/import" });

      chooseFile();

      expect(await screen.findByText("Matching failed; retrying in a few minutes.")).toBeInTheDocument();
      await act(() => vi.advanceTimersByTimeAsync(RETRY_POLL_MS));
      expect(await screen.findByText("Your history is ready")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the server's reason when the file is refused", async () => {
    logIn();
    server.use(
      http.post("*/api/letterboxd/imports", () =>
        HttpResponse.json(
          { detail: "This ZIP contains unsafe file paths.", code: "unsafe_zip" },
          { status: 400 },
        ),
      ),
    );
    renderWithClient(<App />, { route: "/import" });

    chooseFile();

    expect(await screen.findByRole("alert")).toHaveTextContent("unsafe file paths");
  });

  it("summarises the history and deletes it after a confirmation", async () => {
    logIn();
    let history = [
      entry("Interstellar"),
      entry("Perfect Days", { watched: false, in_watchlist: true, match_status: "pending" }),
    ];
    server.use(
      http.get("*/api/me/movies", () => HttpResponse.json(history)),
      http.delete("*/api/me/movies", () => {
        history = [];
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderWithClient(<App />, { route: "/import" });

    expect(
      await screen.findByText("1 watched · 1 on your watchlist · 1 matched to our catalog"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete imported history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(history).toHaveLength(2); // cancelling deletes nothing

    fireEvent.click(screen.getByRole("button", { name: "Delete imported history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete history" }));

    await waitFor(() => expect(screen.queryByText(/watched ·/)).not.toBeInTheDocument());
    expect(history).toHaveLength(0);
  });

  it("is linked from the header when logged in", () => {
    logIn();
    renderWithClient(<App />);
    expect(screen.getByRole("link", { name: "Import" })).toHaveAttribute("href", "/import");
  });
});
