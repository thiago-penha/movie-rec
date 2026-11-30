import { Link, Route, Routes } from "react-router";

import { ServiceStatus } from "./components/ServiceStatus.tsx";
import { SimilarFinder } from "./components/SimilarFinder.tsx";
import { AccountPage, RequireAuth } from "./pages/AccountPage.tsx";
import { LoginPage, RegisterPage } from "./pages/AuthPages.tsx";
import { ForYouPage } from "./pages/ForYouPage.tsx";
import { ImportPage } from "./pages/ImportPage.tsx";
import { useSession } from "./session.ts";

function Header() {
  const session = useSession();
  return (
    <header className="flex items-start justify-between gap-4">
      <div>
        <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">
          <Link to="/">CineMatch</Link>
        </h1>
        <p className="mt-1 text-ink-2">Find films like the ones you love.</p>
      </div>
      {/* flex-wrap: on a phone the links (and a long name) wrap instead of pushing the
          page wider than the screen. */}
      <nav aria-label="Account" className="flex flex-wrap justify-end gap-2 pt-1.5">
        {session ? (
          <>
            <Link
              to="/for-you"
              className="flex h-10 items-center rounded-full px-4 text-sm font-semibold hover:bg-card"
            >
              For you
            </Link>
            <Link
              to="/import"
              className="flex h-10 items-center rounded-full px-4 text-sm font-semibold hover:bg-card"
            >
              Import
            </Link>
            <Link
              to="/account"
              className="flex h-10 items-center rounded-full border border-line px-4 text-sm font-semibold hover:bg-card"
            >
              {session.user.display_name}
            </Link>
          </>
        ) : (
          <Link
            to="/login"
            className="flex h-10 items-center rounded-full border border-line px-4 text-sm font-semibold hover:bg-card"
          >
            Log in
          </Link>
        )}
      </nav>
    </header>
  );
}

export default function App() {
  return (
    <div className="flex min-h-screen flex-col">
      <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-10 px-4 pt-10 pb-16 sm:px-6 lg:px-8">
        <Header />
        <Routes>
          <Route path="/" element={<SimilarFinder />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route
            path="/for-you"
            element={
              <RequireAuth>
                <ForYouPage />
              </RequireAuth>
            }
          />
          <Route
            path="/import"
            element={
              <RequireAuth>
                <ImportPage />
              </RequireAuth>
            }
          />
          <Route
            path="/account"
            element={
              <RequireAuth>
                <AccountPage />
              </RequireAuth>
            }
          />
        </Routes>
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
