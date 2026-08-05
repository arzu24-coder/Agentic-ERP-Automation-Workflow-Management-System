"""Tests for docforensic_common.exceptions"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from docforensic_common.exceptions.http import (
    AppException,
    BadRequestException,
    ConflictException,
    ForbiddenException,
    InternalServerErrorException,
    NotFoundException,
    UnauthorizedException,
    register_exception_handlers,
)


def _make_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    return app


class TestExceptionClasses:
    def test_not_found(self):
        exc = NotFoundException(message="gone")
        assert exc.status_code == 404
        assert exc.message == "gone"

    def test_unauthorized(self):
        exc = UnauthorizedException()
        assert exc.status_code == 401

    def test_forbidden(self):
        exc = ForbiddenException()
        assert exc.status_code == 403

    def test_conflict(self):
        exc = ConflictException()
        assert exc.status_code == 409

    def test_bad_request(self):
        exc = BadRequestException()
        assert exc.status_code == 400

    def test_internal(self):
        exc = InternalServerErrorException()
        assert exc.status_code == 500


class TestExceptionHandler:
    def test_app_exception_returns_json(self):
        app = _make_app()

        @app.get("/fail")
        async def fail():
            raise NotFoundException(message="Item not found")

        client = TestClient(app)
        resp = client.get("/fail")
        assert resp.status_code == 404
        body = resp.json()
        assert body["message"] == "Item not found"
        assert "detail" in body
