"""Match Letterboxd history rows to movies (spec §9): the `match_letterboxd_import` job.

The export has no TMDB ids, only title and year. For each row:
1. Our own catalog: the same title (ignoring case, accents and punctuation) with the year
   off by at most one, or a very similar title with the same year.
2. Otherwise TMDB's search, with the same rules on its top results. A movie found there
   but missing from our catalog is fetched, stored and embedded, so it joins the catalog.
3. Results that look like nothing the user meant: `ambiguous`; no result: `not_found`.
"""

import asyncio
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from common import jobs
from common.models import LetterboxdImport, Movie, UserMovie
from ingestion.ingest import fetch_and_store, tmdb_token
from ingestion.tmdb_client import TmdbClient

logger = logging.getLogger(__name__)

# A title that is only similar must be at least this close, and from the same year. 0.8
# was too loose on a real export: "Paper Tiger" (2026) matched "The Tank", whose
# original title is "Der Tiger" (0.8).
MIN_TITLE_SIMILARITY = 0.9
# For identical titles: Letterboxd and TMDB sometimes disagree by a year (festival vs.
# theatrical release).
MAX_YEAR_GAP = 1
# When TMDB confirms the year (see Candidate.year_confirmed), Letterboxd may list a film
# up to this many years *before* TMDB's main release date: the festival premiere
# ("Turtles Can Fly": 2004 vs 2006, "The Fall": 2006 vs 2008). Never after it: that is a
# re-release, or another work with the same title ("Scenes from a Marriage" 2021, the
# series, vs the 1974 film re-released in 2021).
MAX_PREMIERE_LEAD = 3
# Candidates fetched from our catalog per row, by trigram similarity.
LOCAL_CANDIDATES = 10
TMDB_RESULTS_CHECKED = 5
PROGRESS_EVERY = 25


def normalize_title(title: str) -> str:
    """'Amélie' == 'amelie', 'Lock, Stock & Two Smoking Barrels' == '... and ...'."""
    plain = unicodedata.normalize("NFKD", title)
    plain = "".join(c for c in plain if not unicodedata.combining(c)).casefold()
    plain = plain.replace("&", " and ")
    return " ".join(re.sub(r"[^\w]+", " ", plain).split())


def title_similarity(a: str, b: str) -> float:
    """1.0 for the same normalized title, else difflib's ratio (0..1)."""
    a, b = normalize_title(a), normalize_title(b)
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


@dataclass
class Candidate:
    """A movie that might be the one in the user's history (ours or TMDB's)."""

    key: int  # movies.id for our catalog, tmdb id for TMDB results
    titles: tuple[str, ...]  # title and original title
    year: int | None
    votes: int = 0
    # TMDB's search was filtered by the user's year: TMDB says the film had *a* release
    # that year, even if its main release_date differs. See match_score.
    year_confirmed: bool = False


def match_score(name: str, year: int | None, candidate: Candidate) -> float | None:
    """Confidence that `candidate` is the film (name, year), or None if it is not."""
    target = normalize_title(name)
    titles = [normalize_title(title) for title in candidate.titles if title]
    if year is None or candidate.year is None:
        gap: int | None = None
    elif candidate.year_confirmed and 0 < candidate.year - year <= MAX_PREMIERE_LEAD:
        gap = 0
    else:
        gap = abs(year - candidate.year)

    if target in titles:
        if gap is None:
            return 0.9  # no year to confirm it: only an identical title gets this far
        return 1.0 - 0.05 * gap if gap <= MAX_YEAR_GAP else None
    # Anything less than the same title needs the same year.
    if gap != 0:
        return None
    # Letterboxd sometimes drops the subtitle: "Glass Onion" for TMDB's
    # "Glass Onion: A Knives Out Mystery".
    if any(
        target == normalize_title(title.split(":")[0]) for title in candidate.titles if ":" in title
    ):
        return 0.9
    similarity = max(SequenceMatcher(None, target, title).ratio() for title in titles)
    return round(similarity, 3) if similarity >= MIN_TITLE_SIMILARITY else None


def best_match(name: str, year: int | None, candidates: list[Candidate]) -> Candidate | None:
    scored = [(match_score(name, year, c), c) for c in candidates]
    scored = [(score, c) for score, c in scored if score is not None]
    if not scored:
        return None
    # Highest score; among equals, the most voted (remakes share titles).
    return max(scored, key=lambda pair: (pair[0], pair[1].votes))[1]


def local_candidates(session: Session, name: str) -> list[Candidate]:
    similarity = func.greatest(
        func.similarity(Movie.title, name), func.similarity(Movie.original_title, name)
    )
    rows = session.execute(
        select(Movie.id, Movie.title, Movie.original_title, Movie.year, Movie.vote_count)
        # `%` is pg_trgm's "similarity >= pg_trgm.similarity_threshold" (default 0.3). Unlike
        # `similarity(...) > 0.3`, the operator can use the GIN trigram indexes, so this
        # reads a few rows instead of the whole table (56 ms -> 1-17 ms per row on 10k movies).
        # Short titles still pass: similarity('Up', 'Up') is 1. Only a title with no letter
        # or digit ("?") has no trigrams; it falls through to the TMDB search.
        .where(or_(Movie.title.op("%")(name), Movie.original_title.op("%")(name)))
        .order_by(similarity.desc(), Movie.vote_count.desc())
        .limit(LOCAL_CANDIDATES)
    )
    return [
        Candidate(id_, (title, original), year, votes) for id_, title, original, year, votes in rows
    ]


@dataclass
class TmdbOutcome:
    status: str  # "matched", "ambiguous" or "not_found"
    tmdb_id: int | None = None
    confidence: float | None = None


async def tmdb_match(tmdb: TmdbClient, name: str, year: int | None) -> TmdbOutcome:
    results = await tmdb.search_movie(name, year)
    year_confirmed = year is not None and bool(results)
    if not results and year is not None:
        # The year filter is strict; a film listed a year apart is caught without it.
        results = await tmdb.search_movie(name)
    if not results:
        return TmdbOutcome("not_found")
    candidates = [
        Candidate(
            key=result["id"],
            titles=(result.get("title", ""), result.get("original_title", "")),
            year=int(result["release_date"][:4]) if result.get("release_date") else None,
            # TMDB lists the most relevant first: on a tie, the earlier result wins.
            votes=-position,
            year_confirmed=year_confirmed,
        )
        for position, result in enumerate(results[:TMDB_RESULTS_CHECKED])
    ]
    found = best_match(name, year, candidates)
    if found is None:
        return TmdbOutcome("ambiguous")  # results exist, none is convincingly this film
    return TmdbOutcome("matched", found.key, match_score(name, year, found))


def _update_progress(session: Session, letterboxd_import: LetterboxdImport) -> None:
    letterboxd_import.matched_entries = session.scalar(
        select(func.count()).where(
            UserMovie.import_id == letterboxd_import.id, UserMovie.match_status == "matched"
        )
    )
    session.commit()


async def match_import(session: Session, import_id: uuid.UUID) -> None:
    letterboxd_import = session.get(LetterboxdImport, import_id)
    if letterboxd_import is None:
        return  # the user deleted their data before the job ran
    letterboxd_import.status = "matching"
    session.commit()

    pending = list(
        session.scalars(
            select(UserMovie)
            .where(UserMovie.import_id == import_id, UserMovie.match_status == "pending")
            .order_by(UserMovie.id)
        )
    )
    remote: list[UserMovie] = []
    for count, row in enumerate(pending, start=1):
        found = best_match(row.lb_name, row.lb_year, local_candidates(session, row.lb_name))
        if found:
            row.movie_id = found.key
            row.match_status = "matched"
            row.match_confidence = match_score(row.lb_name, row.lb_year, found)
        else:
            remote.append(row)
        if count % PROGRESS_EVERY == 0:
            _update_progress(session, letterboxd_import)  # the UI polls this counter
    _update_progress(session, letterboxd_import)

    if remote:
        await _match_on_tmdb(session, remote)
    letterboxd_import.status = "done"
    letterboxd_import.error = None
    _update_progress(session, letterboxd_import)
    logger.info(
        "import %s: %d / %d matched",
        import_id,
        letterboxd_import.matched_entries,
        letterboxd_import.total_entries,
    )


async def _match_on_tmdb(session: Session, rows: list[UserMovie]) -> None:
    async with TmdbClient(tmdb_token()) as tmdb:
        # All searches at once; the client's semaphore keeps 10 in flight at most.
        outcomes = await asyncio.gather(
            *(tmdb_match(tmdb, row.lb_name, row.lb_year) for row in rows),
            return_exceptions=True,
        )
        found = {o.tmdb_id for o in outcomes if isinstance(o, TmdbOutcome) and o.tmdb_id}
        new = found - set(session.scalars(select(Movie.tmdb_id).where(Movie.tmdb_id.in_(found))))
        if new:
            # Films the catalog did not have (older, obscure): fetch and store them.
            await fetch_and_store(tmdb, session, new)
    movie_ids = dict(
        session.execute(select(Movie.tmdb_id, Movie.id).where(Movie.tmdb_id.in_(found))).all()
    )

    for row, outcome in zip(rows, outcomes, strict=True):
        if isinstance(outcome, BaseException):
            # A TMDB error after retries: leave the row pending; a re-upload retries it.
            logger.warning("TMDB search failed for %r: %r", row.lb_name, outcome)
        elif outcome.tmdb_id in movie_ids:
            row.movie_id = movie_ids[outcome.tmdb_id]
            row.match_status = "matched"
            row.match_confidence = outcome.confidence
        elif outcome.status == "matched":
            # Found, but its details could not be fetched (a TMDB error): leave it pending
            # like a failed search. "not_found" would stick, since a re-upload keeps it.
            logger.warning("TMDB details failed for %r (tmdb_id=%s)", row.lb_name, outcome.tmdb_id)
        else:
            row.match_status = outcome.status  # "ambiguous" or "not_found"
    session.commit()

    added = [movie_ids[tmdb_id] for tmdb_id in new if tmdb_id in movie_ids]
    if added:
        # One job for all the new films: the worker embeds them in one batch.
        jobs.enqueue(session, "embed_movies", {"movie_ids": added})
