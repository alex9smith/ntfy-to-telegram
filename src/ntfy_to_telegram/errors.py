"""Errors in the format, and with the codes, that ntfy uses."""

from http import HTTPStatus
from typing import TYPE_CHECKING

from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fastapi import FastAPI
    from starlette.requests import Request


class ErrorResponse(BaseModel):
    code: int
    http: int
    error: str


class NtfyError(Exception):
    """An error to return to the client.

    ntfy's codes are the HTTP status followed by two digits.
    """

    def __init__(self, code: int, error: str, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(error)
        self.code = code
        self.http = code // 100
        self.error = error
        self.headers = headers

    def response(self) -> JSONResponse:
        body = ErrorResponse(code=self.code, http=self.http, error=self.error)
        return JSONResponse(body.model_dump(), status_code=self.http, headers=self.headers)


async def _handle_ntfy_error(_request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, NtfyError):  # pragma: no cover
        raise error
    return error.response()


async def _handle_http_exception(_request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, HTTPException):  # pragma: no cover
        raise error
    if error.status_code == HTTPStatus.NOT_FOUND:
        return NtfyError(40401, "page not found").response()
    return NtfyError(error.status_code * 100, error.detail.lower(), error.headers).response()


async def _handle_unexpected_error(_request: Request, _error: Exception) -> JSONResponse:
    # The server logs the traceback.
    return NtfyError(50001, "internal server error").response()


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(NtfyError, _handle_ntfy_error)
    app.add_exception_handler(HTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unexpected_error)
