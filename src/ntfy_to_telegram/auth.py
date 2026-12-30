"""Checks who may publish, with any of the ways that ntfy clients send credentials."""

import binascii
from base64 import b64decode, urlsafe_b64decode
from secrets import compare_digest
from typing import TYPE_CHECKING

from ntfy_to_telegram.errors import NtfyError

if TYPE_CHECKING:
    from starlette.requests import Request

    from ntfy_to_telegram.config import Settings


def check_token(settings: Settings, request: Request) -> None:
    if settings.auth_token is None:
        return
    authorization = request.headers.get("authorization") or _from_query(request)
    token = _extract_token(authorization)
    if not compare_digest(token.encode(), settings.auth_token.get_secret_value().encode()):
        raise NtfyError(40101, "unauthorized", headers={"WWW-Authenticate": "Basic"})


def check_topic(settings: Settings, topic: str) -> None:
    if settings.allowed_topics is None:
        return
    # Compares with every topic, so that the time taken doesn't help to guess one.
    matches = [compare_digest(topic, allowed) for allowed in settings.allowed_topics]
    if not any(matches):
        raise NtfyError(40301, "forbidden")


def _from_query(request: Request) -> str:
    """Read the "auth" parameter, which is an encoded Authorization header."""
    value = request.query_params.get("auth", "")
    try:
        return urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode()
    except binascii.Error, ValueError:
        return ""


def _extract_token(authorization: str) -> str:
    """Return the bearer token, or the password of basic credentials with any username."""
    scheme, _, credentials = authorization.partition(" ")
    match scheme.lower():
        case "bearer":
            return credentials.strip()
        case "basic":
            try:
                return b64decode(credentials).decode().partition(":")[2]
            except binascii.Error, ValueError:
                return ""
        case _:
            return ""
