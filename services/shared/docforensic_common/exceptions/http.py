"""Unified HTTP exception hierarchy for all services.

Extracted from old_mono_app/utils/exception.py with an added helper to
register a global exception handler on a FastAPI app.

Usage::

    from docforensic_common.exceptions.http import (
        AppException,
        NotFoundException,
        register_exception_handlers,
    )

    app = FastAPI()
    register_exception_handlers(app)

    raise NotFoundException(message="Document not found")
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse


class AppException(HTTPException):
    """Base exception that all service code should raise.

    Maps cleanly to an HTTP error response with ``detail`` + ``message``.
    """

    def __init__(
        self,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail: str = "Internal server error",
        message: str = "Internal server error",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message
        super().__init__(status_code=status_code, detail=detail, headers=headers)


# Kept for backward compatibility with monolith name
CustomHttpException = AppException


class NotFoundException(AppException):
    def __init__(self, message: str = "Not found", detail: str | None = None) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail or message,
            message=message,
        )


class UnauthorizedException(AppException):
    def __init__(self, message: str = "Unauthorized", detail: str | None = None) -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail or message,
            message=message,
            headers={"WWW-Authenticate": "Bearer"},
        )


class ForbiddenException(AppException):
    def __init__(self, message: str = "Forbidden", detail: str | None = None) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail or message,
            message=message,
        )


class ConflictException(AppException):
    def __init__(self, message: str = "Conflict", detail: str | None = None) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail or message,
            message=message,
        )


class BadRequestException(AppException):
    def __init__(self, message: str = "Bad request", detail: str | None = None) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail or message,
            message=message,
        )


class InternalServerErrorException(AppException):
    def __init__(self, message: str = "Internal server error", detail: str | None = None) -> None:
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=detail or message,
            message=message,
        )


# ---------------------------------------------------------------------------
# Exception handler registration
# ---------------------------------------------------------------------------

def register_exception_handlers(app: FastAPI) -> None:
    """Attach a global handler for ``AppException`` to *app*.

    Returns a JSON body with ``{detail, message}`` for every
    ``AppException`` raised in route handlers.
    """

    @app.exception_handler(AppException)
    async def _app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "message": exc.message},
            headers=exc.headers,
        )
