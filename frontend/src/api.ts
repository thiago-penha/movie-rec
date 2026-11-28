// Typed calls to the backend. Same-origin paths: the Vite proxy (dev) and Caddy
// (prod) forward /api and /rec to the right service. Every request carries the
// session's token when there is one.

import { getSession, setSession, type User } from "./session.ts";

export type MovieHit = {
  id: number;
  tmdb_id: number;
  title: string;
  year: number | null;
  poster_url: string | null;
};

export type Movie = MovieHit & {
  runtime_min: number | null;
  genres: string[];
};

export type SimilarItem = {
  movie: Movie;
  score: number;
  similarity: number;
};

export type Filters = {
  max_runtime_min?: number;
  min_year?: number;
  max_year?: number;
};

/** A non-2xx answer. `code` is the backend's machine-readable reason (spec §8). */
export class HttpError extends Error {
  status: number;
  code?: string;

  constructor(status: number, code: string | undefined, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const session = getSession();
  const headers = new Headers(init.headers);
  if (session) {
    headers.set("Authorization", `Bearer ${session.token}`);
  }
  const response = await fetch(url, { ...init, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    if (response.status === 401 && session) {
      // The token expired or is no longer valid: log out. A retry then goes out
      // without it, so public pages keep working.
      setSession(null);
    }
    throw new HttpError(response.status, body.code, body.detail ?? `HTTP ${response.status}`);
  }
  return response.json();
}

type TokenResponse = { access_token: string; expires_in: number; user: User };

async function startSession(url: string, body: object): Promise<User> {
  const response = await request<TokenResponse>(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  setSession({
    token: response.access_token,
    user: response.user,
    expiresAt: Date.now() + response.expires_in * 1000,
  });
  return response.user;
}

export function login(email: string, password: string): Promise<User> {
  return startSession("/api/auth/login", { email, password });
}

export function register(email: string, password: string, displayName: string): Promise<User> {
  return startSession("/api/auth/register", { email, password, display_name: displayName });
}

export function logout(): void {
  setSession(null);
}

export function searchMovies(q: string, signal?: AbortSignal): Promise<MovieHit[]> {
  const params = new URLSearchParams({ q, limit: "8" });
  return request(`/api/movies/search?${params}`, { signal });
}

export async function findSimilar(movieIds: number[], filters: Filters): Promise<SimilarItem[]> {
  const body = await request<{ results: SimilarItem[] }>("/rec/similar", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ movie_ids: movieIds, k: 20, filters }),
  });
  return body.results;
}
