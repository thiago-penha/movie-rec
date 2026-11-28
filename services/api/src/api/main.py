from fastapi import APIRouter, FastAPI, Request, Response
from slowapi.errors import RateLimitExceeded

from api import auth, letterboxd, movies
from common.db import ping
from common.errors import ApiError, add_error_handler, error_response

# Every route lives under /api, so Caddy (prod) and the Vite proxy (dev) can route
# by path prefix without rewriting URLs. Docs are moved under the prefix too.
app = FastAPI(
    title="CineMatch API",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)
add_error_handler(app)

app.state.limiter = auth.limiter  # slowapi looks for it here


@app.exception_handler(RateLimitExceeded)
def rate_limited(request: Request, error: RateLimitExceeded) -> Response:
    # Built directly: an exception raised inside a handler would not reach another one.
    return error_response(
        ApiError(429, "rate_limited", "Too many attempts. Wait a minute and try again.")
    )


router = APIRouter(prefix="/api")


@router.get("/health")
def health(response: Response) -> dict[str, str]:
    # 503 when the database is down, so the Docker healthcheck marks the container
    # unhealthy and the frontend shows the service as unreachable.
    db_ok = ping()
    if not db_ok:
        response.status_code = 503
    return {"status": "ok" if db_ok else "error", "db": "ok" if db_ok else "error"}


router.include_router(movies.router)
router.include_router(auth.router)
router.include_router(letterboxd.router)
app.include_router(router)
