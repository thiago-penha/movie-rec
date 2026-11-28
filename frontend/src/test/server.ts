import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import type { Movie, MovieHit, SimilarItem } from "../api.ts";

const movie = (id: number, title: string, year: number): Movie => ({
  id,
  tmdb_id: id * 10,
  title,
  year,
  runtime_min: 120,
  genres: ["Science Fiction"],
  poster_url: null,
});

export const catalog = {
  interstellar: movie(1, "Interstellar", 2014),
  interview: movie(2, "Interview with the Vampire", 1994),
  alien: movie(3, "Alien", 1979),
  arrival: movie(4, "Arrival", 2016),
  aliens: movie(5, "Aliens", 1986),
};

const hit = ({ id, tmdb_id, title, year, poster_url }: Movie): MovieHit => ({
  id,
  tmdb_id,
  title,
  year,
  poster_url,
});

// What /rec/similar returns per seed id; several seeds return the union.
const neighbours: Record<number, Movie[]> = {
  1: [catalog.arrival],
  3: [catalog.aliens],
};

export const ana = { id: "u-1", email: "ana@example.com", display_name: "Ana" };
export const PASSWORD = "correct horse";

const token = (user: typeof ana) =>
  HttpResponse.json({ access_token: "token-for-ana", token_type: "bearer", expires_in: 3600, user });

// Default handlers: every service healthy, a tiny catalog. Tests override them
// with server.use().
export const handlers = [
  http.get("*/api/health", () => HttpResponse.json({ status: "ok" })),
  http.get("*/rec/health", () => HttpResponse.json({ status: "ok" })),
  http.get("*/api/movies/search", ({ request }) => {
    const q = new URL(request.url).searchParams.get("q")!.toLowerCase();
    return HttpResponse.json(
      Object.values(catalog)
        .filter((m) => m.title.toLowerCase().includes(q))
        .map(hit),
    );
  }),
  http.post("*/api/auth/login", async ({ request }) => {
    const { email, password } = (await request.json()) as { email: string; password: string };
    if (email === ana.email && password === PASSWORD) return token(ana);
    return HttpResponse.json(
      { detail: "Wrong email or password.", code: "invalid_credentials" },
      { status: 401 },
    );
  }),
  http.post("*/api/auth/register", async ({ request }) => {
    const { email, display_name } = (await request.json()) as { email: string; display_name: string };
    if (email === ana.email) {
      return HttpResponse.json(
        { detail: "An account with this email already exists.", code: "email_taken" },
        { status: 409 },
      );
    }
    return token({ id: "u-2", email, display_name });
  }),
  // A logged-in user without imported history.
  http.get("*/api/me/movies", () => HttpResponse.json([])),
  http.post("*/rec/similar", async ({ request }) => {
    const { movie_ids } = (await request.json()) as { movie_ids: number[] };
    const results: SimilarItem[] = movie_ids
      .flatMap((id) => neighbours[id] ?? [])
      .map((m) => ({ movie: m, score: 0.9, similarity: 0.9 }));
    return HttpResponse.json({ results });
  }),
];

export const server = setupServer(...handlers);
