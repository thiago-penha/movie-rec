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
  http.post("*/rec/similar", async ({ request }) => {
    const { movie_ids } = (await request.json()) as { movie_ids: number[] };
    const results: SimilarItem[] = movie_ids
      .flatMap((id) => neighbours[id] ?? [])
      .map((m) => ({ movie: m, score: 0.9, similarity: 0.9 }));
    return HttpResponse.json({ results });
  }),
];

export const server = setupServer(...handlers);
