"""The HTTP API."""

import logging
import time
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import TYPE_CHECKING

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel
from starlette.requests import Request  # noqa: TC002 # FastAPI reads it from annotations.

from ntfy_to_telegram.auth import check_token, check_topic
from ntfy_to_telegram.errors import NtfyError, add_error_handlers
from ntfy_to_telegram.formatting import render
from ntfy_to_telegram.message import (
    Message,
    create_message,
    request_from_json,
    request_from_parameters,
)
from ntfy_to_telegram.openapi import ERRORS, JSON_BODY, TEXT_BODY, complete_openapi
from ntfy_to_telegram.telegram import (
    MessageRejectedError,
    RateLimitedError,
    TelegramClient,
    TelegramError,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from starlette.middleware.base import RequestResponseEndpoint
    from starlette.responses import Response

    from ntfy_to_telegram.config import Settings
    from ntfy_to_telegram.message import PublishRequest

logger = logging.getLogger(__name__)

# Longer messages than Telegram allows are accepted and shortened, but not without limit.
MAX_BODY_SIZE = 128 * 1024


class Health(BaseModel):
    healthy: bool


async def _log_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
    """Log each request by its route, since the URL can hold credentials or a secret topic."""
    start = time.perf_counter()
    response = await call_next(request)
    route = getattr(request.scope.get("route"), "path", "unknown path")
    duration = (time.perf_counter() - start) * 1000
    level = logging.DEBUG if route == "/v1/health" else logging.INFO
    logger.log(level, "%s %s %d %.0fms", request.method, route, response.status_code, duration)
    return response


async def _read_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_SIZE:
            raise NtfyError(41303, "request body too large")
    return bytes(body)


async def _deliver(telegram: TelegramClient, message: Message) -> None:
    rendered = render(message)
    try:
        try:
            await telegram.send(rendered.rich)
        except MessageRejectedError as error:
            logger.warning("Sending %s again without formatting (%s)", message.id, error)
            await telegram.send(rendered.plain)
    except RateLimitedError as error:
        logger.error("Could not deliver %s: %s", message.id, error)  # noqa: TRY400 # The traceback adds nothing.
        headers = {"Retry-After": str(error.retry_after)}
        raise NtfyError(42901, "limit reached: too many requests", headers) from error
    except TelegramError as error:
        logger.error("Could not deliver %s: %s", message.id, error)  # noqa: TRY400 # The traceback adds nothing.
        raise NtfyError(50201, "could not deliver the message to Telegram") from error
    logger.info("Delivered %s", message.id)


def create_app(settings: Settings, telegram: TelegramClient | None = None) -> FastAPI:
    client = telegram or TelegramClient(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        yield
        await client.close()

    app = FastAPI(
        title="ntfy-to-telegram",
        description="An ntfy-compatible publish API that forwards messages to Telegram.",
        version=version("ntfy-to-telegram"),
        license_info={"name": "MIT", "identifier": "MIT"},
        # The interactive docs load scripts from a CDN, and their paths are valid ntfy topics.
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.middleware("http")(_log_request)
    add_error_handlers(app)

    publisher = APIRouter(tags=["publish"], responses=ERRORS)

    async def publish(request: PublishRequest) -> Message:
        check_topic(settings, request.topic)
        message = create_message(request)
        await _deliver(client, message)
        return message

    @app.get("/v1/health", operation_id="getHealth", tags=["health"])
    async def health() -> Health:
        """Report that the service is up. This doesn't contact Telegram."""
        return Health(healthy=True)

    @publisher.put(
        "/", operation_id="putJson", openapi_extra=JSON_BODY, response_model_exclude_none=True
    )
    @publisher.post(
        "/", operation_id="postJson", openapi_extra=JSON_BODY, response_model_exclude_none=True
    )
    async def publish_json(request: Request) -> Message:
        """Publish a message as JSON."""
        check_token(settings, request)
        return await publish(request_from_json(await _read_body(request)))

    @publisher.get("/{topic}/publish", operation_id="getPublish", response_model_exclude_none=True)
    @publisher.get("/{topic}/send", operation_id="getSend", response_model_exclude_none=True)
    @publisher.get("/{topic}/trigger", operation_id="getTrigger", response_model_exclude_none=True)
    async def publish_by_get(topic: str, request: Request) -> Message:
        """Publish a message with a GET request, for webhooks that can't send anything else."""
        check_token(settings, request)
        return await publish(
            request_from_parameters(topic, b"", request.headers, request.query_params)
        )

    @publisher.put(
        "/{topic}",
        operation_id="putText",
        openapi_extra=TEXT_BODY,
        response_model_exclude_none=True,
    )
    @publisher.post(
        "/{topic}",
        operation_id="postText",
        openapi_extra=TEXT_BODY,
        response_model_exclude_none=True,
    )
    async def publish_text(topic: str, request: Request) -> Message:
        """Publish a message whose text is the request's body."""
        check_token(settings, request)
        body = await _read_body(request)
        return await publish(
            request_from_parameters(topic, body, request.headers, request.query_params)
        )

    @publisher.put(
        "/{topic}/{sequence_id}",
        operation_id="putInSequence",
        openapi_extra=TEXT_BODY,
        response_model_exclude_none=True,
    )
    @publisher.post(
        "/{topic}/{sequence_id}",
        operation_id="postInSequence",
        openapi_extra=TEXT_BODY,
        response_model_exclude_none=True,
    )
    async def publish_in_sequence(topic: str, sequence_id: str, request: Request) -> Message:
        """Publish a message with a sequence ID. An update arrives as a new message."""
        check_token(settings, request)
        body = await _read_body(request)
        return await publish(
            request_from_parameters(topic, body, request.headers, request.query_params, sequence_id)
        )

    app.include_router(publisher)
    complete_openapi(app)
    return app
