import { ServiceStatus } from "./components/ServiceStatus.tsx";
import { SimilarFinder } from "./components/SimilarFinder.tsx";

export default function App() {
  return (
    <div className="flex min-h-screen flex-col">
      <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-10 px-4 pt-10 pb-16 sm:px-6 lg:px-8">
        <header>
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">CineMatch</h1>
          <p className="mt-1 text-ink-2">Find films like the ones you love.</p>
        </header>
        <SimilarFinder />
      </main>
      {/* TMDB's terms of use require this notice and their logo, less prominent than ours. */}
      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-5 text-sm text-ink-2 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <a href="https://www.themoviedb.org/" target="_blank" rel="noreferrer" className="shrink-0">
              <img src="/tmdb-logo.svg" alt="TMDB" className="h-3" />
            </a>
            <span>
              Movie data from TMDB. This product uses the TMDB API but is not endorsed or certified
              by TMDB.
            </span>
          </div>
          <div className="flex gap-4" aria-label="Service status">
            <ServiceStatus name="api" url="/api/health" />
            <ServiceStatus name="recommender" url="/rec/health" />
          </div>
        </div>
      </footer>
    </div>
  );
}
