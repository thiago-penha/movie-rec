import type { SimilarItem } from "../api.ts";

export const GRID = "grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-x-4 gap-y-8 sm:gap-x-5";

function formatRuntime(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (!hours) return `${minutes}m`;
  return rest ? `${hours}h ${rest}m` : `${hours}h`;
}

export function ResultCard({ item, showSimilarity = true }: { item: SimilarItem; showSimilarity?: boolean }) {
  const { movie } = item;
  // Cosine similarity, shown as is. Embedding models squeeze it into a narrow band
  // (~80-95%), so the order matters more than the number itself.
  const percent = Math.round(item.similarity * 100);
  return (
    <li className="group flex flex-col gap-2.5">
      {/* The poster is the content: no card chrome around it, only a hairline edge so
          dark posters keep their shape on a dark background. */}
      <div className="overflow-hidden rounded-lg bg-track shadow-md ring-1 ring-ink/10 motion-safe:transition-transform motion-safe:group-hover:-translate-y-1">
        {movie.poster_url ? (
          <img
            src={movie.poster_url}
            alt={`Poster of ${movie.title}`}
            loading="lazy"
            className="aspect-[2/3] w-full object-cover"
          />
        ) : (
          <div className="flex aspect-[2/3] w-full items-center justify-center p-3 text-center text-sm text-ink-2">
            {movie.title}
          </div>
        )}
      </div>
      {/* flex-1: the text takes the spare height, so every bar in a row lines up even
          when a title wraps to two lines. */}
      <div className="flex flex-1 flex-col gap-0.5">
        <h3 className="leading-snug font-semibold">{movie.title}</h3>
        <p className="text-sm text-ink-2">
          {[movie.year, movie.runtime_min && formatRuntime(movie.runtime_min)].filter(Boolean).join(" · ")}
        </p>
        <p className="truncate text-xs text-ink-2">{movie.genres.slice(0, 3).join(", ")}</p>
      </div>
      {showSimilarity && (
        <div className="flex items-center gap-2" title="Cosine similarity to the closest film you picked">
          <div className="h-1 flex-1 rounded-full bg-track">
            <div className="h-1 rounded-full bg-accent" style={{ width: `${percent}%` }} />
          </div>
          <span className="text-xs text-ink-2 tabular-nums">{percent}% similar</span>
        </div>
      )}
    </li>
  );
}

export function Skeleton({ label = "Finding similar movies…" }: { label?: string }) {
  // Shapes of the coming grid instead of a spinner: the page keeps its layout.
  return (
    <div role="status">
      <span className="sr-only">{label}</span>
      <ul aria-hidden="true" className={GRID}>
        {Array.from({ length: 10 }, (_, i) => (
          <li key={i} className="flex flex-col gap-2.5">
            <div className="aspect-[2/3] rounded-lg bg-track motion-safe:animate-pulse" />
            <div className="h-4 w-3/4 rounded bg-track" />
            <div className="h-3 w-1/2 rounded bg-track" />
          </li>
        ))}
      </ul>
    </div>
  );
}

type Props = {
  items: SimilarItem[] | undefined;
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
};

export function Results({ items, isLoading, isError, onRetry }: Props) {
  if (isError) {
    return (
      <div role="alert" className="flex max-w-xl flex-col items-start gap-3 rounded-xl bg-error-bg p-5 text-error">
        <p>Could not reach the recommender. Check your connection and try again.</p>
        <button
          type="button"
          onClick={onRetry}
          className="h-10 rounded-full border border-current px-4 text-sm font-semibold"
        >
          Try again
        </button>
      </div>
    );
  }
  if (isLoading) {
    return <Skeleton />;
  }
  if (!items) {
    return null;
  }
  if (items.length === 0) {
    return <p className="text-ink-2">No similar movies match these filters. Try widening them.</p>;
  }
  return (
    <ul aria-label="Similar movies" className={GRID}>
      {items.map((item) => (
        <ResultCard key={item.movie.id} item={item} />
      ))}
    </ul>
  );
}
