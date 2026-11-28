"""The error shape every endpoint returns (spec §8): {"detail": "...", "code": "..."}.

`detail` is for people, `code` is for the frontend to branch on (it never parses text).
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.headers = headers


def error_response(error: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        content={"detail": error.detail, "code": error.code},
        headers=error.headers,
    )


def add_error_handler(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def handle(_: Request, error: ApiError) -> JSONResponse:
        return error_response(error)
