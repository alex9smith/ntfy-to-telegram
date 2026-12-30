"""The HTTP API."""

import logging
import time
from importlib.metadata import version
from typing import TYPE_CHECKING

from fastapi import FastAPI
from pydantic import BaseModel

from ntfy_to_telegram.errors import add_error_handlers

if TYPE_CHECKING:
    from starlette.middleware.base import RequestResponseEndpoint
    from starlette.requests import Request
    from starlette.responses import Response

logger = logging.getLogger(__name__)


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


def create_app() -> FastAPI:
    app = FastAPI(
        title="ntfy-to-telegram",
        description="An ntfy-compatible publish API that forwards messages to Telegram.",
        version=version("ntfy-to-telegram"),
        license_info={"name": "MIT", "identifier": "MIT"},
        # The interactive docs load scripts from a CDN, and their paths are valid ntfy topics.
        docs_url=None,
        redoc_url=None,
    )
    app.middleware("http")(_log_request)
    add_error_handlers(app)

    @app.get("/v1/health", operation_id="getHealth", tags=["health"])
    async def health() -> Health:
        """Report that the service is up. This doesn't contact Telegram."""
        return Health(healthy=True)

    return app
