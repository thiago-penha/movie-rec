"""Command line for one-off ingestion tasks.

docker compose run --rm ingestion python -m ingestion.cli seed --limit 10000
docker compose run --rm ingestion python -m ingestion.cli embed --all
docker compose run --rm ingestion python -m ingestion.cli reviews
docker compose run --rm ingestion python -m ingestion.cli neighbors "Interstellar" --k 10
docker compose run --rm -T ingestion python -m ingestion.cli eval-data > tmdb.json  # eval-data
"""

import argparse
import asyncio
import logging
import sys
import time

from sqlalchemy.orm import Session

from common.db import get_sessionmaker
from ingestion import eval_data
from ingestion.embed import embed_movies
from ingestion.ingest import MissingTokenError, seed
from ingestion.neighbors import find_movie, nearest
from ingestion.reviews import update_reviews


def _seed(session: Session, args: argparse.Namespace) -> None:
    start = time.monotonic()
    try:
        report = asyncio.run(seed(session, args.limit))
    except MissingTokenError as error:
        raise SystemExit(str(error)) from None  # one clear line, no traceback
    print(
        f"seed done in {time.monotonic() - start:.0f} s: {report.upserted} upserted, "
        f"{report.not_found} not found, {report.failed} failed"
    )
    if report.failed:
        raise SystemExit(1)  # a failed movie is worth noticing; re-running retries it


def _embed(session: Session, args: argparse.Namespace) -> None:
    start = time.monotonic()
    report = embed_movies(session)
    print(
        f"embed done in {time.monotonic() - start:.0f} s: {report.embedded} embedded, "
        f"{report.unchanged} unchanged"
    )


def _reviews(session: Session, args: argparse.Namespace) -> None:
    start = time.monotonic()
    try:
        report = asyncio.run(update_reviews(session))
    except MissingTokenError as error:
        raise SystemExit(str(error)) from None
    print(
        f"reviews done in {time.monotonic() - start:.0f} s: {report.new_reviews} new reviews, "
        f"{report.chunks} chunks embedded"
    )


def _neighbors(session: Session, args: argparse.Namespace) -> None:
    movie = find_movie(session, args.title)
    if movie is None:
        raise SystemExit(f"no movie found for {args.title!r}")
    print(f"nearest to {movie.title} ({movie.year}):")
    for neighbor in nearest(session, movie, args.k):
        print(f"  {neighbor.similarity:.3f}  {neighbor.title} ({neighbor.year})")


def _eval_data(session: Session, args: argparse.Namespace) -> None:
    try:
        data = asyncio.run(eval_data.build(session))
    except MissingTokenError as error:
        raise SystemExit(str(error)) from None
    # stdout carries only the JSON (logs go to stderr), so it can be redirected to a file.
    sys.stdout.write(eval_data.to_json(data))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ingestion.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    seed_parser = commands.add_parser("seed", help="fetch the most voted TMDB movies")
    seed_parser.add_argument("--limit", type=int, default=10_000, help="how many movies")
    seed_parser.set_defaults(run=_seed)

    embed_parser = commands.add_parser("embed", help="compute missing or outdated embeddings")
    # Required flag, so a bare `embed` does not start a long job by accident.
    embed_parser.add_argument("--all", action="store_true", required=True, help="every movie")
    embed_parser.set_defaults(run=_embed)

    reviews_parser = commands.add_parser(
        "reviews", help="fetch TMDB reviews for the catalog, chunk and embed the new ones"
    )
    reviews_parser.set_defaults(run=_reviews)

    neighbors_parser = commands.add_parser("neighbors", help="movies closest to a movie")
    neighbors_parser.add_argument("title")
    neighbors_parser.add_argument("--k", type=int, default=10, help="how many")
    neighbors_parser.set_defaults(run=_neighbors)

    eval_parser = commands.add_parser(
        "eval-data", help="print the Phase 9 evaluation data (TMDB lists and collections)"
    )
    eval_parser.set_defaults(run=_eval_data)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # httpx (TMDB) and httpx2 (Hugging Face downloads) log every request at INFO;
    # 10k lines would bury the progress messages.
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    with get_sessionmaker()() as session:
        args.run(session, args)


if __name__ == "__main__":
    main()
