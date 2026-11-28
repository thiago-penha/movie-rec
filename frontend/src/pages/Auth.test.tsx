import { fireEvent, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import App from "../App.tsx";
import { findSimilar } from "../api.ts";
import { getSession, setSession } from "../session.ts";
import { renderWithClient } from "../test/render.tsx";
import { ana, PASSWORD, server } from "../test/server.ts";

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function submit(name: string) {
  fireEvent.click(screen.getByRole("button", { name }));
}

const account = () => screen.getByRole("navigation", { name: "Account" });

describe("logging in", () => {
  it("logs in, goes home and shows the user's name", async () => {
    renderWithClient(<App />, { route: "/login" });

    fill("Email", ana.email);
    fill("Password", PASSWORD);
    submit("Log in");

    await waitFor(() => expect(account()).toHaveTextContent("Ana"));
    expect(await screen.findByRole("heading", { name: "Films you love" })).toBeInTheDocument();
    expect(getSession()?.token).toBe("token-for-ana");
  });

  it("shows the server's message for a wrong password", async () => {
    renderWithClient(<App />, { route: "/login" });

    fill("Email", ana.email);
    fill("Password", "wrong password");
    submit("Log in");

    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong email or password.");
    expect(getSession()).toBeNull();
  });

  it("registers a new account", async () => {
    renderWithClient(<App />, { route: "/register" });

    fill("Name", "Bia");
    fill("Email", "bia@example.com");
    fill("Password", "long enough");
    submit("Create account");

    await waitFor(() => expect(account()).toHaveTextContent("Bia"));
  });

  it("explains a duplicate email", async () => {
    renderWithClient(<App />, { route: "/register" });

    fill("Name", "Ana");
    fill("Email", ana.email);
    fill("Password", "long enough");
    submit("Create account");

    expect(await screen.findByRole("alert")).toHaveTextContent("already exists");
  });
});

describe("protected pages", () => {
  it("send anonymous users to log in, then back where they were going", async () => {
    renderWithClient(<App />, { route: "/account" });

    expect(screen.getByRole("heading", { name: "Log in" })).toBeInTheDocument();
    fill("Email", ana.email);
    fill("Password", PASSWORD);
    submit("Log in");

    expect(await screen.findByRole("heading", { name: "Account" })).toBeInTheDocument();
    expect(screen.getByText(ana.email)).toBeInTheDocument();

    submit("Log out");
    await waitFor(() => expect(account()).toHaveTextContent("Log in"));
    expect(getSession()).toBeNull();
  });
});

describe("the token", () => {
  it("is sent with requests, and a 401 logs the user out", async () => {
    setSession({ token: "token-for-ana", user: ana, expiresAt: Date.now() + 60_000 });
    let authorization: string | null = null;
    server.use(
      http.post("*/rec/similar", ({ request }) => {
        authorization = request.headers.get("Authorization");
        return HttpResponse.json({ detail: "Expired.", code: "token_expired" }, { status: 401 });
      }),
    );

    await expect(findSimilar([1], {})).rejects.toMatchObject({ status: 401, code: "token_expired" });

    expect(authorization).toBe("Bearer token-for-ana");
    expect(getSession()).toBeNull();
  });

  it("survives a reload, unless it has expired", async () => {
    const { vi } = await import("vitest");
    setSession({ token: "kept", user: ana, expiresAt: Date.now() + 60_000 });
    vi.resetModules(); // a fresh copy of session.ts reads localStorage like a page load
    expect((await import("../session.ts")).getSession()?.token).toBe("kept");

    setSession({ token: "old", user: ana, expiresAt: Date.now() - 1 });
    vi.resetModules();
    expect((await import("../session.ts")).getSession()).toBeNull();
  });
});
