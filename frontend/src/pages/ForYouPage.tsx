import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { Link } from "react-router";

import { type BecauseYouLiked, getRecommendations } from "../api.ts";
import { GRID, ResultCard, Skeleton } from "../components/Results.tsx";
import { useSession } from "../session.ts";

// One "Because you liked X" row: a strip that scrolls sideways, like a shelf.
function Carousel({ row }: { row: BecauseYouLiked }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-4">
      <h2 id={headingId} className="text-lg font-semibold">
        Because you liked <span className="italic">{row.movie.title}</span>
      </h2>
      {/* tabIndex: a region that scrolls must be reachable by keyboard (arrow keys
          scroll it once focused). Snap points stop the strip on a poster edge. */}
      <ul
        tabIndex={0}
        aria-label={`Films similar to ${row.movie.title}`}
        className="flex snap-x gap-4 overflow-x-auto pb-3 focus-visible:rounded-lg focus-visible:outline-2 focus-visible:outline-accent sm:gap-5 [&>li]:w-36 [&>li]:shrink-0 [&>li]:snap-start sm:[&>li]:w-40"
      >
        {row.results.map((item) => (
          <ResultCard key={item.movie.id} item={item} explainSeeds={[row.movie.id]} />
        ))}
      </ul>
    </section>
  );
}

export function ForYouPage() {
  const session = useSession();
  const recommendations = useQuery({
    queryKey: ["recommendations", session?.user.id],
    queryFn: getRecommendations,
  });

  const intro = (
    <div>
      <h2 className="text-2xl font-bold tracking-tight">For you</h2>
      <p className="mt-2 text-ink-2">
        Picked from everything you have watched and rated on Letterboxd. Films you have seen never
        show up here.
      </p>
    </div>
  );

  if (recommendations.isError) {
    return (
      <div className="flex flex-col gap-6">
        {intro}
        <div role="alert" className="flex max-w-xl flex-col items-start gap-3 rounded-xl bg-error-bg p-5 text-error">
          <p>Could not load your recommendations. Check your connection and try again.</p>
          <button
            type="button"
            onClick={() => recommendations.refetch()}
            className="h-10 rounded-full border border-current px-4 text-sm font-semibold"
          >
            Try again
          </button>
        </div>
      </div>
    );
  }

  if (recommendations.isPending) {
    return (
      <div className="flex flex-col gap-6">
        {intro}
        <Skeleton label="Finding films for you…" />
      </div>
    );
  }

  const { results, because_you_liked: rows } = recommendations.data;
  if (results.length === 0 && rows.length === 0) {
    // Nothing to build a taste from yet: the next step is the import.
    return (
      <div className="flex flex-col gap-6">
        {intro}
        <div className="flex max-w-xl flex-col items-start gap-3 rounded-xl border border-line bg-card p-5">
          <p className="text-lg font-semibold">No history yet</p>
          <p className="text-ink-2">
            Import your Letterboxd history and CineMatch recommends films from what you have watched
            and how you rated it. If you just imported, matching may still be running.
          </p>
          <Link
            to="/import"
            className="flex h-11 items-center rounded-full bg-accent px-5 font-semibold text-on-accent shadow-sm hover:brightness-110"
          >
            Import from Letterboxd →
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-10">
      {intro}
      {results.length > 0 && (
        <section aria-labelledby="taste-heading" className="flex flex-col gap-5">
          <h2 id="taste-heading" className="text-lg font-semibold">
            Picked for your taste
          </h2>
          <ul aria-label="Recommended films" className={GRID}>
            {results.map((item) => (
              // No "% similar" bar: the score is a cosine to the centered taste vector
              // (~0.2), only meaningful for ordering, and would read as a poor match.
              <ResultCard key={item.movie.id} item={item} showSimilarity={false} explainSeeds={[]} />
            ))}
          </ul>
        </section>
      )}
      {rows.map((row) => (
        <Carousel key={row.movie.id} row={row} />
      ))}
    </div>
  );
}
