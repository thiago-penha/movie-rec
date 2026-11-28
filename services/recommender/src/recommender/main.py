import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Response
from sqlalchemy.orm import Session

# get_session closes the session after the request, which rolls back the read-only
# transaction and with it the SET LOCAL settings of the vector search.
from common.auth import OptionalUser
from common.db import get_session, ping
from common.errors import ApiError, add_error_handler
from recommender import repository
from recommender.schemas import MovieOut, SimilarItem, SimilarRequest, SimilarResponse
from recommender.similar import SeedNotFoundError, similar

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
    return SimilarResponse(
        results=[
            SimilarItem(
                movie=MovieOut.from_movie(result.movie),
                score=result.score,
                similarity=result.similarity,
            )
            for result in results
        ]
    )


app.include_router(router)
