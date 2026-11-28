"""Background worker: takes jobs from the Postgres queue (common.jobs) and runs them.

Run with: python -m ingestion.worker
"""

import asyncio
import logging
import signal
import threading
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from common import jobs
from common.db import get_sessionmaker
from common.models import LetterboxdImport
from ingestion.embed import embed_movies
from ingestion.ingest import ingest_movie
from ingestion.letterboxd import match_import

logger = logging.getLogger("ingestion.worker")

# How long to wait before checking again when the queue is empty. Short enough that
# an on-demand job (e.g. a Letterboxd import) starts within seconds.
POLL_INTERVAL_SECONDS = 5.0

Handler = Callable[[Session, dict[str, Any]], None]


def _ingest_movie(session: Session, payload: dict[str, Any]) -> None:
    # The handler is sync like the rest of the worker; asyncio.run gives the async
    # TMDB client an event loop for the duration of this one job.
    asyncio.run(ingest_movie(session, int(payload["tmdb_id"])))


def _embed_movies(session: Session, payload: dict[str, Any]) -> None:
    # The model loads on the first embed job (a few seconds) and stays in memory.
    embed_movies(session, [int(movie_id) for movie_id in payload["movie_ids"]])


def _match_letterboxd_import(session: Session, payload: dict[str, Any]) -> None:
    import_id = uuid.UUID(payload["import_id"])
    try:
        asyncio.run(match_import(session, import_id))
    except Exception as error:
        # Show the failure on the import (the UI polls it) instead of "matching"
        # forever, then re-raise so the queue retries the job with backoff.
        session.rollback()
        letterboxd_import = session.get(LetterboxdImport, import_id)
        if letterboxd_import is not None:
            letterboxd_import.status = "failed"
            letterboxd_import.error = "Matching failed; it will be retried automatically."
            session.commit()
        raise error


# Job type -> function that runs it.
HANDLERS: dict[str, Handler] = {
    "ingest_movie": _ingest_movie,
    "embed_movies": _embed_movies,
    "match_letterboxd_import": _match_letterboxd_import,
}


def run_once(session: Session, handlers: dict[str, Handler] = HANDLERS) -> bool:
    """Run one job if one is due. Returns False when the queue had nothing to do."""
    job = jobs.claim_next(session)
    if job is None:
        return False
    # Plain values: rollback() below expires ORM objects, and reading job.id after it
    # would need another query.
    job_id, job_type = job.id, job.type
    handler = handlers.get(job_type)
    try:
        if handler is None:
            raise ValueError(f"no handler for job type {job_type!r}")
        handler(session, job.payload)
    except Exception as error:
        # Log and record the error, then keep the worker alive for the next job.
        session.rollback()  # the handler may have left a failed transaction open
        logger.exception("job %s (%s) failed", job_id, job_type)
        jobs.mark_failed(session, job_id, repr(error))
    else:
        jobs.mark_done(session, job_id)
        logger.info("job %s (%s) done", job_id, job_type)
    return True


def run(stop: threading.Event, interval: float = POLL_INTERVAL_SECONDS) -> None:
    """Loop until `stop` is set: run due jobs back to back, then wait when idle."""
    with get_sessionmaker()() as session:
        while not stop.is_set():
            if run_once(session):
                continue
            # Only when idle: re-queue jobs left `running` by a worker that died.
            if requeued := jobs.requeue_stale(session):
                logger.warning("re-queued %d stale jobs", requeued)
                continue
            # Event.wait instead of time.sleep: it returns as soon as `stop` is set,
            # so the container shuts down at once instead of finishing the wait.
            stop.wait(interval)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for name in ("httpx", "httpx2"):  # one INFO line per HTTP request otherwise
        logging.getLogger(name).setLevel(logging.WARNING)
    stop = threading.Event()

    # `docker compose stop` sends SIGTERM. A process running as PID 1 in a container
    # gets no default signal handlers, so without this Docker waits 10 s and kills it.
    # The current job finishes before the loop checks `stop` again.
    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("received signal %s, shutting down", signum)
        stop.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("worker started")
    run(stop)
    logger.info("worker stopped")


if __name__ == "__main__":
    main()
