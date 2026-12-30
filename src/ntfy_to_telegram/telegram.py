"""A client for the one Telegram Bot API method this service needs."""

import asyncio
import logging
import random
from http import HTTPStatus
from typing import TYPE_CHECKING, Literal

import httpx2
from pydantic import BaseModel, ValidationError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ntfy_to_telegram.config import Settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
# Bounds the whole delivery, waits included, since the publisher is waiting for a response.
DELIVERY_TIMEOUT = 25.0
REQUEST_TIMEOUT = 8.0
BACKOFF_BASE = 0.5
BACKOFF_MAX = 8.0


class CopyText(BaseModel):
    text: str


class Button(BaseModel):
    text: str
    url: str | None = None
    copy_text: CopyText | None = None


class InlineKeyboard(BaseModel):
    inline_keyboard: list[list[Button]]


class LinkPreview(BaseModel):
    is_disabled: bool = False
    url: str | None = None


class TelegramMessage(BaseModel):
    """The parameters of sendMessage, apart from the chat."""

    text: str
    parse_mode: Literal["HTML"] | None = None
    disable_notification: bool = False
    link_preview_options: LinkPreview = LinkPreview(is_disabled=True)
    reply_markup: InlineKeyboard | None = None


class TelegramError(Exception):
    """The message could not be delivered."""


class MessageRejectedError(TelegramError):
    """Telegram refused the content of the message or the chat, so a retry can't help."""


class RateLimitedError(TelegramError):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"rate limited for {retry_after}s")
        self.retry_after = retry_after


class _ResponseParameters(BaseModel):
    retry_after: int | None = None


class _ApiResponse(BaseModel):
    ok: bool = False
    description: str = "no description"
    parameters: _ResponseParameters = _ResponseParameters()


class TelegramClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._chat_id = settings.telegram_chat_id
        base_url = str(settings.telegram_api_url).rstrip("/")
        self._url = f"{base_url}/bot{settings.telegram_bot_token.get_secret_value()}/sendMessage"
        self._http = httpx2.AsyncClient(timeout=REQUEST_TIMEOUT, transport=transport)
        self._sleep = sleep

    async def close(self) -> None:
        await self._http.aclose()

    async def send(self, message: TelegramMessage) -> None:
        """Deliver a message, retrying with backoff while the failure looks temporary.

        If a connection fails after Telegram accepted the message, the retry sends it again. A
        repeated notification is better than a lost one.
        """
        payload = {"chat_id": self._chat_id, **message.model_dump(exclude_none=True)}
        clock = asyncio.get_running_loop().time
        deadline = clock() + DELIVERY_TIMEOUT
        try:
            async with asyncio.timeout_at(deadline):
                for attempt in range(1, MAX_ATTEMPTS + 1):
                    failure = await self._attempt(payload)
                    if failure is None:
                        return
                    delay = _backoff(attempt, failure)
                    if attempt == MAX_ATTEMPTS or clock() + delay >= deadline:
                        raise failure
                    logger.warning(
                        "Attempt %d of %d failed (%s), retrying in %.1fs",
                        attempt,
                        MAX_ATTEMPTS,
                        failure,
                        delay,
                    )
                    await self._sleep(delay)
        except TimeoutError:
            msg = "timed out"
            raise TelegramError(msg) from None

    async def _attempt(self, payload: dict[str, object]) -> TelegramError | None:
        """Send once. Returns an error that is worth retrying, and raises one that isn't."""
        try:
            response = await self._http.post(self._url, json=payload)
        except httpx2.RequestError as error:
            # Only the type, since the error can refer to the URL, which contains the token.
            return TelegramError(type(error).__name__)

        try:
            body = _ApiResponse.model_validate_json(response.content)
        except ValidationError:
            body = _ApiResponse()
        if response.is_success and body.ok:
            return None

        summary = f"HTTP {response.status_code}: {body.description}"
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            return RateLimitedError(max(body.parameters.retry_after or 1, 1))
        if response.status_code == HTTPStatus.BAD_REQUEST:
            raise MessageRejectedError(summary)
        if response.is_client_error:
            raise TelegramError(summary)
        return TelegramError(summary)


def _backoff(attempt: int, failure: TelegramError) -> float:
    """Exponential backoff with jitter, but never sooner than Telegram asked for."""
    ceiling = min(BACKOFF_BASE * 2 ** (attempt - 1), BACKOFF_MAX)
    delay = random.uniform(ceiling / 2, ceiling)  # noqa: S311 # Not used for security.
    return failure.retry_after + delay if isinstance(failure, RateLimitedError) else delay
