import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy.orm import Session

# get_session closes the session after the request, which rolls back the read-only
# transaction and with it the SET LOCAL settings of the vector search.
from common.auth import CurrentUser, OptionalUser
from common.db import get_session, ping
from common.errors import ApiError, add_error_handler, error_response
from recommender import repository
from recommender.explain import explain
from recommender.history import for_user
from recommender.schemas import (
    BecauseYouLiked,
    ExplainRequest,
    ExplainResponse,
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

# Per client IP, in memory (one worker), like the api service (decision 023). Only the
# LLM endpoint is limited for now: it is the one that costs money (spec §10.2).
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter  # slowapi looks for it here


@app.exception_handler(RateLimitExceeded)
def rate_limited(request: Request, error: RateLimitExceeded) -> Response:
    return error_response(ApiError(429, "rate_limited", "Too many requests. Wait a minute."))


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


@router.post(
    "/explain", response_model=ExplainResponse, responses={401: {}, 404: {}, 429: {}, 503: {}}
)
@limiter.limit("5/minute")
def explain_movie(
    request: Request,  # slowapi reads the client IP from it
    body: ExplainRequest,
    session: Annotated[Session, Depends(get_session)],
    # Login required: quotas are per user, and anonymous users get no LLM (spec §10.2).
    user: CurrentUser,
):
    start = time.perf_counter()
    result = explain(session, user.id, body.movie_id, body.seed_ids)
    log.info(
        "explain movie=%d seeds=%d cached=%s took=%.0fms",
        body.movie_id,
        len(body.seed_ids),
        result.cached,
        (time.perf_counter() - start) * 1000,
    )
    return ExplainResponse(movie_id=result.movie_id, reason=result.reason, cached=result.cached)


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
