import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Response
from sqlalchemy.orm import Session

# get_session closes the session after the request, which rolls back the read-only
# transaction and with it the SET LOCAL settings of the vector search.
from common.auth import CurrentUser, OptionalUser
from common.db import get_session, ping
from common.errors import ApiError, add_error_handler
from recommender import repository
from recommender.history import for_user
from recommender.schemas import (
    BecauseYouLiked,
    MovieOut,
    RecommendationsResponse,
    SimilarItem,
    SimilarRequest,
    SimilarResponse,
)
from recommender.similar import Result, SeedNotFoundError, similar

# uvicorn only configures its own loggers; this makes ours print too.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("recommender")

# Same idea as the api service: everything under one path prefix (/rec).
app = FastAPI(
    title="CineMatch Recommender",
    docs_url="/rec/docs",
    redoc_url=None,
    openapi_url="/rec/openapi.json",
)
add_error_handler(app)

router = APIRouter(prefix="/rec")


@router.get("/health")
def health(response: Response) -> dict[str, str]:
    # Same contract as /api/health. "model_loaded" comes with the embedding model,
    # in Phase 10/11 (decision 020): /similar only reads stored vectors.
    db_ok = ping()
    if not db_ok:
        response.status_code = 503
    return {"status": "ok" if db_ok else "error", "db": "ok" if db_ok else "error"}


@router.post("/similar", response_model=SimilarResponse, responses={401: {}, 404: {}})
def similar_movies(
    request: SimilarRequest,
    session: Annotated[Session, Depends(get_session)],
    # Optional login: anonymous users get plain results; logged-in users never get
    # back a movie they have watched (decision 006). A bad token is a 401.
    user: OptionalUser,
):
    start = time.perf_counter()
    watched = repository.watched_movie_ids(session, user.id) if user else []
    try:
        results = similar(
            session,
            request.movie_ids,
            k=request.k,
            strategy=request.strategy,
            filters=request.filters,
            exclude_ids=watched,
        )
    except SeedNotFoundError as error:
        raise ApiError(404, "seed_not_found", str(error)) from None
    log.info(
        "similar seeds=%d strategy=%s k=%d results=%d took=%.1fms",
        len(request.movie_ids),
        request.strategy,
        request.k,
        len(results),
        (time.perf_counter() - start) * 1000,
    )
    return SimilarResponse(results=_items(results))


@router.get("/me/recommendations", response_model=RecommendationsResponse, responses={401: {}})
def my_recommendations(
    session: Annotated[Session, Depends(get_session)],
    user: CurrentUser,
    k: Annotated[int, Query(ge=1, le=50)] = 20,
):
    start = time.perf_counter()
    for_you = for_user(session, user.id, k)
    log.info(
        "recommendations results=%d rows=%d took=%.1fms",
        len(for_you.results),
        len(for_you.rows),
        (time.perf_counter() - start) * 1000,
    )
    return RecommendationsResponse(
        results=_items(for_you.results),
        because_you_liked=[
            BecauseYouLiked(movie=MovieOut.from_movie(row.seed), results=_items(row.results))
            for row in for_you.rows
        ],
    )


def _items(results: list[Result]) -> list[SimilarItem]:
    return [
        SimilarItem(
            movie=MovieOut.from_movie(result.movie),
            score=result.score,
            similarity=result.similarity,
        )
        for result in results
    ]


app.include_router(router)
