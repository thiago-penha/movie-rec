"""Letterboxd import and the user's history (spec §8.1, §9)."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from api.auth import limiter
from api.letterboxd_export import MAX_UPLOAD_BYTES, Entry, ExportError, read_upload
from api.movies import poster_url
from common import jobs
from common.auth import CurrentUser
from common.db import get_session
from common.errors import ApiError
from common.models import LetterboxdImport, Movie, User, UserMovie

# Rows per INSERT: Postgres allows 65,535 parameters per statement, 12 per row here.
INSERT_BATCH = 1000
UNMATCHED = ("ambiguous", "not_found")

router = APIRouter()


class ImportCreated(BaseModel):
    import_id: uuid.UUID


class UnmatchedEntry(BaseModel):
    name: str
    year: int | None
    status: str


class ImportStatus(BaseModel):
    id: uuid.UUID
    status: str
    total_entries: int
    matched_entries: int
    error: str | None
    unmatched: list[UnmatchedEntry]


class HistoryMovie(BaseModel):
    id: int
    title: str
    year: int | None
    poster_url: str | None


class HistoryEntry(BaseModel):
    name: str
    year: int | None
    rating: float | None
    liked: bool
    watched: bool
    in_watchlist: bool
    watched_date: date | None
    match_status: str
    movie: HistoryMovie | None


def store_import(
    session: Session, user: User, filename: str, entries: list[Entry], full_export: bool
) -> LetterboxdImport:
    """Merge the entries into the user's history and queue the matching, in one commit.

    One transaction: the import, its rows and the matching job appear together or not at
    all. The upload succeeds even when the worker is down; the job waits in the queue.
    """
    letterboxd_import = LetterboxdImport(
        user_id=user.id, filename=filename[:255], total_entries=len(entries)
    )
    session.add(letterboxd_import)
    session.flush()  # assigns letterboxd_import.id

    rows = [
        {
            "user_id": user.id,
            "import_id": letterboxd_import.id,
            "lb_uri": entry.uri,
            "lb_name": entry.name,
            "lb_year": entry.year,
            "rating": entry.rating,
            "liked": entry.liked,
            "watched": entry.watched,
            "watched_date": entry.watched_date,
            "rewatch": entry.rewatch,
            "review_text": entry.review,
            "in_watchlist": entry.in_watchlist,
        }
        for entry in entries
    ]
    for start in range(0, len(rows), INSERT_BATCH):
        statement = insert(UserMovie).values(rows[start : start + INSERT_BATCH])
        new = statement.excluded
        # Same title and year as before: keep the earlier match, so a re-upload does not
        # redo work. Changed on Letterboxd: match it again.
        same_film = (UserMovie.lb_name == new.lb_name) & (
            UserMovie.lb_year.is_not_distinct_from(new.lb_year)
        )
        statement = statement.on_conflict_do_update(
            # Re-uploading updates rows instead of duplicating them (spec §9).
            index_elements=[UserMovie.user_id, UserMovie.lb_uri],
            set_={
                **{key: new[key] for key in rows[0] if key not in ("user_id", "lb_uri")},
                "movie_id": case((same_film, UserMovie.movie_id), else_=None),
                "match_status": case((same_film, UserMovie.match_status), else_="pending"),
                "match_confidence": case((same_film, UserMovie.match_confidence), else_=None),
            },
        )
        session.execute(statement)

    if full_export:
        # The ZIP is the whole history: a film removed on Letterboxd goes away here too.
        # Every film in this upload now carries this import's id (the upsert set it), so
        # the rows still pointing at an older import are exactly the removed films.
        session.execute(
            delete(UserMovie).where(
                UserMovie.user_id == user.id, UserMovie.import_id != letterboxd_import.id
            )
        )

    counts = dict(
        session.execute(
            select(UserMovie.match_status, func.count())
            .where(UserMovie.import_id == letterboxd_import.id)
            .group_by(UserMovie.match_status)
        ).all()
    )
    letterboxd_import.matched_entries = counts.get("matched", 0)
    if counts.get("pending"):
        jobs.enqueue(session, "match_letterboxd_import", {"import_id": str(letterboxd_import.id)})
    else:
        letterboxd_import.status = "done"  # everything was matched by an earlier import
    session.commit()
    return letterboxd_import


@router.post("/letterboxd/imports", status_code=202, responses={400: {}, 413: {}})
@limiter.limit("5/minute")
def upload_export(
    request: Request,  # slowapi reads the client IP from it
    file: UploadFile,
    user: CurrentUser,
    session: Annotated[Session, Depends(get_session)],
) -> ImportCreated:
    # shortcut: Starlette has already received the whole body at this point; the 10 MB
    # check only bounds what we parse. Caddy's request_body max_size caps it in
    # production (Phase 14).
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "file_too_large", "The file is larger than 10 MB.")
    try:
        entries, full_export = read_upload(file.filename or "", data)
    except ExportError as error:
        raise ApiError(400, error.code, error.message) from None
    # The raw file is not kept (spec §9): only the parsed rows are stored.
    letterboxd_import = store_import(session, user, file.filename or "", entries, full_export)
    return ImportCreated(import_id=letterboxd_import.id)


@router.get("/letterboxd/imports/{import_id}", responses={404: {}})
def import_status(
    import_id: uuid.UUID, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> ImportStatus:
    letterboxd_import = session.get(LetterboxdImport, import_id)
    # Someone else's import is "not found", not "forbidden": no hint that it exists.
    if letterboxd_import is None or letterboxd_import.user_id != user.id:
        raise ApiError(404, "import_not_found", "Import not found.")
    unmatched = session.execute(
        select(UserMovie.lb_name, UserMovie.lb_year, UserMovie.match_status)
        .where(UserMovie.import_id == import_id, UserMovie.match_status.in_(UNMATCHED))
        .order_by(UserMovie.lb_name)
    )
    return ImportStatus(
        id=letterboxd_import.id,
        status=letterboxd_import.status,
        total_entries=letterboxd_import.total_entries,
        matched_entries=letterboxd_import.matched_entries,
        error=letterboxd_import.error,
        unmatched=[
            UnmatchedEntry(name=name, year=year, status=status) for name, year, status in unmatched
        ],
    )


@router.get("/me/movies")
def my_movies(
    user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> list[HistoryEntry]:
    rows = session.execute(
        select(UserMovie, Movie)
        .outerjoin(Movie, Movie.id == UserMovie.movie_id)
        .where(UserMovie.user_id == user.id)
        .order_by(UserMovie.watched_date.desc().nulls_last(), UserMovie.lb_name)
    )
    return [
        HistoryEntry(
            name=entry.lb_name,
            year=entry.lb_year,
            rating=entry.rating,
            liked=entry.liked,
            watched=entry.watched,
            in_watchlist=entry.in_watchlist,
            watched_date=entry.watched_date,
            match_status=entry.match_status,
            movie=HistoryMovie(
                id=movie.id,
                title=movie.title,
                year=movie.year,
                poster_url=poster_url(movie.poster_path),
            )
            if movie
            else None,
        )
        for entry, movie in rows
    ]


@router.delete("/me/movies", status_code=204)
def delete_my_movies(
    user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> Response:
    """Forget everything imported from Letterboxd (decision 006). The account stays."""
    # Imports cascade to their user_movies rows (ON DELETE CASCADE on import_id).
    session.execute(delete(LetterboxdImport).where(LetterboxdImport.user_id == user.id))
    session.commit()
    return Response(status_code=204)
