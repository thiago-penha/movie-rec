// Typed calls to the backend. Same-origin paths: the Vite proxy (dev) and Caddy
// (prod) forward /api and /rec to the right service.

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

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return response.json();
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
