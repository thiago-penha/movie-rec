import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

# get_session closes the session after the request, which rolls back the read-only
# transaction and with it the SET LOCAL settings of the vector search.
from common.db import get_session, ping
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

router = APIRouter(prefix="/rec")


@router.get("/health")
def health(response: Response) -> dict[str, str]:
    # Same contract as /api/health. "model_loaded" comes with the embedding model,
    # in Phase 10/11 (decision 020): /similar only reads stored vectors.
    db_ok = ping()
    if not db_ok:
        response.status_code = 503
    return {"status": "ok" if db_ok else "error", "db": "ok" if db_ok else "error"}


@router.post("/similar", response_model=SimilarResponse, responses={404: {}})
def similar_movies(request: SimilarRequest, session: Annotated[Session, Depends(get_session)]):
    start = time.perf_counter()
    try:
        results = similar(
            session,
            request.movie_ids,
            k=request.k,
            strategy=request.strategy,
            filters=request.filters,
        )
    except SeedNotFoundError as error:
        return JSONResponse(
            status_code=404, content={"detail": str(error), "code": "seed_not_found"}
        )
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
