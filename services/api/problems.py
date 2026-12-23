"""RFC 9457 problem details for every error response (`application/problem+json`)."""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

from studio_core.crashes import report_crash
from studio_core.errors import ProviderError, StudioError
from studio_core.providers.explain import explain

PROBLEM_JSON = "application/problem+json"
log = structlog.stdlib.get_logger("api")


class Problem(BaseModel):
    """Error body. `code` is stable and machine-readable (e.g. `budget_exceeded`)."""

    model_config = ConfigDict(extra="allow")

    type: str
    title: str
    status: int
    detail: str
    code: str
    instance: str | None = None


PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    "4XX": {"model": Problem, "content": {PROBLEM_JSON: {}}, "description": "Client error"},
    "5XX": {"model": Problem, "content": {PROBLEM_JSON: {}}, "description": "Server error"},
}


def problem_response(
    problem: dict[str, Any], headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        problem, status_code=int(problem["status"]), media_type=PROBLEM_JSON, headers=headers
    )


def _http_code(status: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        405: "method_not_allowed",
        409: "conflict",
        422: "invalid_input",
        429: "rate_limited",
    }.get(status, "http_error")


def install_problem_handlers(app: FastAPI) -> None:
    @app.exception_handler(StudioError)
    async def studio_error(request: Request, exc: StudioError) -> JSONResponse:
        if exc.status >= 500:
            log.error("request.failed", code=exc.code, detail=exc.detail, path=request.url.path)
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        problem = exc.to_problem(instance=request.url.path)
        if isinstance(exc, ProviderError) and (explained := explain(exc.detail)):
            # Words the creator understands first; the technical message stays (ST-10).
            problem.update(detail=explained.title, hint=explained.hint, technical=exc.detail)
        return problem_response(problem, headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return problem_response(
            {
                "type": "/problems/invalid_input",
                "title": "Invalid input",
                "status": 422,
                "detail": f"{len(errors)} validation error(s)",
                "code": "invalid_input",
                "instance": request.url.path,
                "errors": errors,
            }
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _http_code(exc.status_code)
        return problem_response(
            {
                "type": f"/problems/{code}",
                "title": code.replace("_", " ").capitalize(),
                "status": exc.status_code,
                "detail": str(exc.detail),
                "code": code,
                "instance": request.url.path,
            },
            dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("request.crashed", path=request.url.path)
        report_crash(exc)
        return problem_response(
            {
                "type": "/problems/internal_error",
                "title": "Internal error",
                "status": 500,
                "detail": "Unexpected error; see server logs.",
                "code": "internal_error",
                "instance": request.url.path,
            }
        )
