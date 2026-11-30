import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";

import {
  deleteMyMovies,
  errorMessage,
  getImport,
  getMyMovies,
  type ImportStatus,
  uploadExport,
} from "../api.ts";

// How often to ask for progress while matching runs (spec Phase 7).
export const POLL_MS = 2000;
// A failed import is not final: the worker retries it with backoff (30 s, 1 min, 2 min...),
// so keep asking, less often, until it is done.
export const RETRY_POLL_MS = 30_000;

function DropZone({ onFile, busy }: { onFile: (file: File) => void; busy: boolean }) {
  const [dragging, setDragging] = useState(false);
  return (
    // A <label> around the file input: clicking anywhere opens the file picker, and the
    // input stays the accessible control (keyboard and screen readers use it directly).
    <label
      onDragOver={(event) => {
        event.preventDefault(); // allow dropping
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        const file = event.dataTransfer.files[0];
        if (file) onFile(file);
      }}
      className={`flex cursor-pointer flex-col items-center gap-2 rounded-2xl border-2 border-dashed px-6 py-10 text-center transition-colors focus-within:border-accent ${
        dragging ? "border-accent bg-accent-soft" : "border-line bg-card hover:border-ink-2"
      } ${busy ? "pointer-events-none opacity-60" : ""}`}
    >
      <span className="text-lg font-semibold">Drop your Letterboxd export here</span>
      <span className="text-sm text-ink-2">or click to choose the .zip (or ratings.csv)</span>
      <input
        type="file"
        accept=".zip,.csv"
        disabled={busy}
        className="sr-only"
        aria-label="Letterboxd export file"
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) onFile(file);
          event.target.value = ""; // choosing the same file again still triggers onChange
        }}
      />
    </label>
  );
}

function Progress({ status }: { status: ImportStatus }) {
  const { total_entries: total, matched_entries: matched } = status;
  const percent = total ? Math.round((matched / total) * 100) : 0;
  const label = {
    pending: "Waiting for the matcher to start…",
    matching: `Matching your films: ${matched} of ${total}`,
    done: `Done: ${matched} of ${total} films matched`,
    failed: status.error ?? "Matching failed.",
  }[status.status];

  return (
    <div className="flex flex-col gap-3">
      {/* role=status: screen readers announce the changing text politely. */}
      <p role="status" className={status.status === "failed" ? "text-error" : "font-medium"}>
        {label}
      </p>
      <div
        role="progressbar"
        aria-label="Films matched"
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={matched}
        className="h-2 overflow-hidden rounded-full bg-track"
      >
        <div className="h-2 rounded-full bg-accent transition-[width]" style={{ width: `${percent}%` }} />
      </div>
      {status.status === "done" && (
        // The end of the task gets a clear confirmation and the next step, so the page
        // does not look stuck once the bar is full.
        <div className="flex flex-col items-start gap-3 rounded-xl border border-line bg-card p-5">
          <p className="flex items-center gap-2 text-lg font-semibold">
            <span
              aria-hidden="true"
              className="flex h-6 w-6 items-center justify-center rounded-full bg-accent text-sm text-on-accent"
            >
              ✓
            </span>
            Your history is ready
          </p>
          <p className="text-ink-2">
            Your recommendations now come from what you have watched and rated, and films you have
            seen no longer show up when you look for similar films.
          </p>
          <Link
            to="/for-you"
            className="flex h-11 items-center rounded-full bg-accent px-5 font-semibold text-on-accent shadow-sm hover:brightness-110"
          >
            See films for you →
          </Link>
        </div>
      )}
      {status.status === "done" && status.unmatched.length > 0 && (
        <details className="rounded-xl border border-line bg-card p-4">
          <summary className="cursor-pointer font-medium">
            {status.unmatched.length} films not found in our catalog
          </summary>
          <ul className="mt-3 flex flex-col gap-1 text-sm">
            {status.unmatched.map((entry) => (
              <li key={`${entry.name}-${entry.year}`}>
                {entry.name} {entry.year && <span className="text-ink-2">({entry.year})</span>}
                {entry.status === "ambiguous" && (
                  <span className="text-ink-2"> · several possible matches</span>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function History({ onDeleted }: { onDeleted: () => void }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const history = useQuery({ queryKey: ["my-movies"], queryFn: getMyMovies });
  const remove = useMutation({
    mutationFn: deleteMyMovies,
    onSuccess: () => {
      setConfirming(false);
      queryClient.setQueryData(["my-movies"], []);
      onDeleted();
    },
  });

  const entries = history.data ?? [];
  if (entries.length === 0) return null;
  const watched = entries.filter((entry) => entry.watched).length;
  const watchlist = entries.filter((entry) => entry.in_watchlist && !entry.watched).length;
  const matched = entries.filter((entry) => entry.match_status === "matched").length;

  return (
    <section aria-labelledby="history-heading" className="flex flex-col gap-3 border-t border-line pt-6">
      <h3 id="history-heading" className="font-semibold">
        Your imported history
      </h3>
      <p className="text-ink-2">
        {watched} watched · {watchlist} on your watchlist · {matched} matched to our catalog
      </p>
      {confirming ? (
        // Deleting cannot be undone (only re-uploaded), so it takes a second, explicit step.
        <div role="alert" className="flex flex-col gap-3 rounded-xl bg-error-bg p-4 text-error">
          <p>Delete your imported Letterboxd history from CineMatch? Your account stays.</p>
          <div className="flex gap-3">
            <button
              type="button"
              onClick={() => remove.mutate()}
              disabled={remove.isPending}
              className="h-10 rounded-full bg-error px-4 text-sm font-semibold text-bg"
            >
              Delete history
            </button>
            <button
              type="button"
              onClick={() => setConfirming(false)}
              className="h-10 rounded-full border border-current px-4 text-sm font-semibold"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setConfirming(true)}
          className="h-10 self-start rounded-full border border-line px-4 text-sm font-semibold hover:bg-card"
        >
          Delete imported history…
        </button>
      )}
    </section>
  );
}

export function ImportPage() {
  const queryClient = useQueryClient();
  const [importId, setImportId] = useState<string | null>(null);

  const upload = useMutation({ mutationFn: uploadExport, onSuccess: setImportId });
  const status = useQuery({
    queryKey: ["import", importId],
    queryFn: () => getImport(importId!),
    enabled: importId !== null,
    // Ask again every 2 s until the matching has finished.
    refetchInterval: (query) => {
      const current = query.state.data?.status;
      if (current === "done") return false;
      return current === "failed" ? RETRY_POLL_MS : POLL_MS;
    },
  });
  const finished = status.data?.status === "done";
  useEffect(() => {
    // Once, when matching finishes: the history summary below now has matches to show.
    if (finished) void queryClient.invalidateQueries({ queryKey: ["my-movies"] });
  }, [finished, queryClient]);

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Import from Letterboxd</h2>
        <p className="mt-2 text-ink-2">
          On Letterboxd, open <strong className="text-ink">Settings → Data → Export your data</strong>{" "}
          and upload the .zip here. CineMatch keeps your films, ratings, likes and watchlist,
          never the file itself.
        </p>
      </div>
      <DropZone onFile={(file) => upload.mutate(file)} busy={upload.isPending} />
      {upload.isError && (
        <p role="alert" className="rounded-lg bg-error-bg px-3 py-2 text-error">
          {errorMessage(upload.error)}
        </p>
      )}
      {upload.isPending && <p role="status">Uploading…</p>}
      {status.data && <Progress status={status.data} />}
      <History onDeleted={() => setImportId(null)} />
    </div>
  );
}
