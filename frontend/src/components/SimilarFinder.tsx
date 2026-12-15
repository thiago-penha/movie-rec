import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Fragment, useId, useState } from "react";

import { type Filters, findSimilar, type MovieHit } from "../api.ts";
import { useSession } from "../session.ts";
import { MovieSearch } from "./MovieSearch.tsx";
import { Results } from "./Results.tsx";

const MAX_SEEDS = 5;

type FilterInputs = { maxRuntime: string; minYear: string; maxYear: string };

function toFilters(inputs: FilterInputs): Filters {
  // Empty input = no filter. Number inputs give strings; "" must not become 0.
  const number = (value: string) => (value.trim() ? Number(value) : undefined);
  return {
    max_runtime_min: number(inputs.maxRuntime),
    min_year: number(inputs.minYear),
    max_year: number(inputs.maxYear),
  };
}

// The picked films as small posters joined by "+": CineMatch blends what they have
// in common, and this strip is where that shows.
function SeedStrip({ seeds, onRemove }: { seeds: MovieHit[]; onRemove: (id: number) => void }) {
  return (
    <ul aria-label="Selected movies" className="flex flex-wrap items-center gap-x-2 gap-y-3">
      {seeds.map((seed, i) => (
        <Fragment key={seed.id}>
          {i > 0 && (
            <li aria-hidden="true" className="text-xl font-light text-ink-2">
              +
            </li>
          )}
          <li className="flex items-center gap-3 rounded-xl border border-line bg-card py-1.5 pr-1.5 pl-1.5 shadow-sm">
            {seed.poster_url ? (
              <img src={seed.poster_url} alt="" className="h-14 w-[38px] rounded-md object-cover" />
            ) : (
              <span className="h-14 w-[38px] rounded-md bg-track" aria-hidden="true" />
            )}
            <span className="flex flex-col leading-tight">
              <span className="max-w-[12rem] truncate font-semibold">{seed.title}</span>
              {seed.year && <span className="text-sm text-ink-2">{seed.year}</span>}
            </span>
            <button
              type="button"
              aria-label={`Remove ${seed.title}`}
              onClick={() => onRemove(seed.id)}
              className="flex h-9 w-9 items-center justify-center rounded-full text-lg text-ink-2 hover:bg-track hover:text-ink"
            >
              ×
            </button>
          </li>
        </Fragment>
      ))}
    </ul>
  );
}

function NumberField(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  min?: number;
  placeholder?: string;
}) {
  return (
    <label className="flex flex-col gap-1.5 text-sm font-medium">
      {props.label}
      <input
        type="number"
        inputMode="numeric"
        min={props.min}
        placeholder={props.placeholder}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
        className="h-11 w-36 rounded-lg border border-line bg-card px-3 text-base font-normal text-ink placeholder:text-ink-2/70 focus:border-accent focus:ring-3 focus:ring-accent/25 focus:outline-none"
      />
    </label>
  );
}

export function SimilarFinder() {
  const [seeds, setSeeds] = useState<MovieHit[]>([]);
  const [inputs, setInputs] = useState<FilterInputs>({ maxRuntime: "", minYear: "", maxYear: "" });
  const [filtersOpen, setFiltersOpen] = useState(false);
  const filtersId = useId();
  // Filters take effect when the button is pressed (not on every keystroke); null
  // means the button was never pressed. Seed changes after that update the results
  // right away.
  const [applied, setApplied] = useState<Filters | null>(null);
  const session = useSession();
  const ids = seeds.map((seed) => seed.id);
  const activeFilters = Object.values(inputs).filter((value) => value.trim()).length;

  const similar = useQuery({
    // The user is part of the key: logged in, watched movies are left out, so the
    // same seeds give different results after logging in or out.
    queryKey: ["similar", ids, applied, session?.user.id],
    queryFn: () => findSimilar(ids, applied!),
    enabled: applied !== null && ids.length > 0,
    // Keep showing the previous results while the new ones load (no blank flash
    // when a chip is removed).
    placeholderData: keepPreviousData,
    retry: 1,
  });

  const setInput = (key: keyof FilterInputs) => (value: string) =>
    setInputs((current) => ({ ...current, [key]: value }));

  return (
    <div className="flex flex-col gap-10">
      <section aria-labelledby="seeds-heading" className="flex max-w-3xl flex-col gap-4">
        <h2 id="seeds-heading" className="text-lg font-semibold">
          Films you love
        </h2>
        <MovieSearch
          onSelect={(movie) => setSeeds((current) => [...current, movie])}
          excludeIds={ids}
          disabled={seeds.length >= MAX_SEEDS}
        />
        {seeds.length > 0 ? (
          <SeedStrip
            seeds={seeds}
            onRemove={(id) => setSeeds((current) => current.filter((s) => s.id !== id))}
          />
        ) : (
          <p className="text-sm text-ink-2">
            Pick one to five films. With several, the results mix what each one is close to.
          </p>
        )}

        <form
          onSubmit={(event) => {
            event.preventDefault();
            setApplied(toFilters(inputs));
          }}
          className="flex flex-col gap-4"
        >
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="submit"
              disabled={seeds.length === 0}
              className="h-11 rounded-full bg-accent px-6 font-semibold text-on-accent shadow-sm transition-[filter] hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Find similar
            </button>
            {/* Progressive disclosure: most searches need no filter. */}
            <button
              type="button"
              aria-expanded={filtersOpen}
              aria-controls={filtersId}
              onClick={() => setFiltersOpen((open) => !open)}
              className="flex h-11 items-center gap-2 rounded-full border border-line px-4 text-sm font-medium hover:bg-card"
            >
              Filters
              {activeFilters > 0 && (
                <span className="rounded-full bg-ink px-1.5 text-xs leading-5 text-bg">
                  {activeFilters}
                </span>
              )}
              <svg
                aria-hidden="true"
                viewBox="0 0 20 20"
                className={`h-4 w-4 text-ink-2 motion-safe:transition-transform ${filtersOpen ? "rotate-180" : ""}`}
              >
                <path
                  fill="currentColor"
                  d="M5.22 7.72a.75.75 0 0 1 1.06 0L10 11.44l3.72-3.72a.75.75 0 1 1 1.06 1.06l-4.25 4.25a.75.75 0 0 1-1.06 0L5.22 8.78a.75.75 0 0 1 0-1.06Z"
                />
              </svg>
            </button>
          </div>
          <div id={filtersId} hidden={!filtersOpen} className="flex flex-wrap gap-4">
            <NumberField
              label="Max runtime (min)"
              min={1}
              placeholder="e.g. 120"
              value={inputs.maxRuntime}
              onChange={setInput("maxRuntime")}
            />
            <NumberField
              label="From year"
              placeholder="e.g. 1990"
              value={inputs.minYear}
              onChange={setInput("minYear")}
            />
            <NumberField
              label="To year"
              placeholder="e.g. 2010"
              value={inputs.maxYear}
              onChange={setInput("maxYear")}
            />
          </div>
        </form>
      </section>

      {seeds.length > 0 && applied !== null && (
        <section aria-labelledby="results-heading" className="flex flex-col gap-5">
          <h2 id="results-heading" className="text-lg font-semibold">
            Similar films
            {similar.data && similar.data.length > 0 && (
              <span className="ml-2 font-normal text-ink-2">{similar.data.length}</span>
            )}
          </h2>
          <Results
            items={similar.data}
            seedIds={ids}
            isLoading={similar.isPending && similar.fetchStatus === "fetching"}
            isError={similar.isError}
            onRetry={() => similar.refetch()}
          />
        </section>
      )}
    </div>
  );
}
