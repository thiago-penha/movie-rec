import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";

import { type MovieHit, searchMovies } from "../api.ts";

// Wait this long after the last keystroke before searching: one request per pause
// instead of one per letter. 200 ms + ~60 ms of request stays under the ~300 ms goal.
const DEBOUNCE_MS = 200;
const MIN_CHARS = 2;

function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

type Props = {
  onSelect: (movie: MovieHit) => void;
  excludeIds: number[];
  disabled?: boolean;
};

export function MovieSearch({ onSelect, excludeIds, disabled = false }: Props) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listId = useId();
  const term = useDebounced(text.trim(), DEBOUNCE_MS);
  const enabled = term.length >= MIN_CHARS;

  const { data, isFetching, isError } = useQuery({
    queryKey: ["search", term],
    // The signal cancels a request whose answer is no longer wanted (typing went on).
    queryFn: ({ signal }) => searchMovies(term, signal),
    enabled,
    staleTime: 60_000,
  });
  const hits = enabled ? (data ?? []).filter((hit) => !excludeIds.includes(hit.id)) : [];
  const showList = open && enabled;

  function choose(hit: MovieHit) {
    onSelect(hit);
    setText("");
    setActive(0);
    setOpen(false);
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((i) => Math.min(i + 1, hits.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (event.key === "Enter" && showList && hits[active]) {
      event.preventDefault();
      choose(hits[active]);
    } else if (event.key === "Escape") {
      setOpen(false);
    }
  }

  return (
    <div className="relative">
      {/* Magnifier: the familiar sign for a search field. Decorative, the label names it. */}
      <svg
        aria-hidden="true"
        viewBox="0 0 20 20"
        className="pointer-events-none absolute top-1/2 left-4 h-5 w-5 -translate-y-1/2 text-ink-2"
      >
        <path
          fill="currentColor"
          d="M8.5 3a5.5 5.5 0 0 1 4.38 8.83l3.65 3.64a.75.75 0 1 1-1.06 1.06l-3.64-3.65A5.5 5.5 0 1 1 8.5 3Zm0 1.5a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z"
        />
      </svg>
      <label htmlFor={`${listId}-input`} className="sr-only">
        Search a movie
      </label>
      <input
        id={`${listId}-input`}
        type="text"
        role="combobox"
        aria-expanded={showList}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={showList && hits[active] ? `${listId}-${hits[active].id}` : undefined}
        autoComplete="off"
        disabled={disabled}
        placeholder={disabled ? "Five films picked: remove one to add another" : "Search a film you love, e.g. Interstellar"}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setActive(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
        className="h-12 w-full rounded-xl border border-line bg-card pr-4 pl-11 text-base text-ink shadow-sm outline-none placeholder:text-ink-2 focus:border-accent focus:ring-3 focus:ring-accent/25 disabled:opacity-60"
      />
      {showList && (
        <ul
          id={listId}
          role="listbox"
          aria-label="Matching movies"
          className="absolute z-20 mt-2 max-h-[26rem] w-full overflow-auto rounded-xl border border-line bg-card p-1 shadow-xl"
        >
          {isError && <li className="px-3 py-3 text-sm text-error">Search is unavailable right now.</li>}
          {!isError && hits.length === 0 && (
            <li className="px-3 py-3 text-sm text-ink-2">
              {isFetching ? "Searching…" : "No movies found."}
            </li>
          )}
          {hits.map((hit, i) => (
            <li
              key={hit.id}
              id={`${listId}-${hit.id}`}
              role="option"
              aria-selected={i === active}
              // mousedown, not click: click fires after the input's blur, which has
              // already closed the list.
              onMouseDown={(event) => {
                event.preventDefault();
                choose(hit);
              }}
              onMouseEnter={() => setActive(i)}
              className={`flex min-h-14 cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 ${i === active ? "bg-accent-soft" : ""}`}
            >
              {hit.poster_url ? (
                <img src={hit.poster_url} alt="" className="h-12 w-8 rounded object-cover" />
              ) : (
                <span className="h-12 w-8 rounded bg-track" aria-hidden="true" />
              )}
              <span className="font-medium">{hit.title}</span>
              {hit.year && <span className="text-sm text-ink-2">{hit.year}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
