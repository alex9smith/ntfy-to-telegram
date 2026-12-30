"""Starts the server."""

import logging
import sys

import uvicorn
from pydantic import ValidationError

from ntfy_to_telegram.app import create_app
from ntfy_to_telegram.config import Settings

logger = logging.getLogger(__name__)


def serve() -> int:
    try:
        settings = Settings()
    except ValidationError as error:
        for detail in error.errors(include_input=False, include_context=False, include_url=False):
            name = str(detail["loc"][0]).upper()
            sys.stderr.write(f"Invalid environment variable {name}: {detail['msg']}\n")
        return 2

    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # These log request URLs, and Telegram's contain the bot token.
    for name in ("httpx2", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    if settings.auth_token is None and settings.allowed_topics is None:
        logger.warning("Anyone who can reach this service can publish. Set AUTH_TOKEN to stop that")

    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",  # noqa: S104 # It runs in a container.
        port=settings.port,
        access_log=False,  # The app logs requests itself, without their URLs.
        log_config=None,
        server_header=False,
    )
    return 0
