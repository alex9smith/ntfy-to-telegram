import asyncio
import json
from typing import TYPE_CHECKING

import httpx2
import pytest

from ntfy_to_telegram import telegram
from ntfy_to_telegram.config import Settings
from ntfy_to_telegram.telegram import (
    Button,
    InlineKeyboard,
    MessageRejectedError,
    RateLimitedError,
    TelegramClient,
    TelegramError,
    TelegramMessage,
)
from tests.conftest import BOT_TOKEN, CHAT_ID

if TYPE_CHECKING:
    from collections.abc import Callable

OK = httpx2.Response(200, json={"ok": True, "result": {}})
MESSAGE = TelegramMessage(text="Hello")


def failure(status: int, description: str = "Failed", **parameters: int) -> httpx2.Response:
    body = {"ok": False, "description": description, "parameters": parameters}
    return httpx2.Response(status, json=body)


class FakeTelegram:
    """Plays back responses, and records the requests and the waits between them."""

    def __init__(self, *outcomes: httpx2.Response | Exception) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx2.Request] = []
        self.sleeps: list[float] = []
        self.client = TelegramClient(
            Settings(), transport=httpx2.MockTransport(self._handle), sleep=self._sleep
        )

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def _sleep(self, delay: float) -> None:
        self.sleeps.append(delay)


async def test_send() -> None:
    fake = FakeTelegram(OK)
    keyboard = InlineKeyboard(inline_keyboard=[[Button(text="Open", url="https://example.com")]])
    await fake.client.send(TelegramMessage(text="Hello", parse_mode="HTML", reply_markup=keyboard))
    await fake.client.close()

    [request] = fake.requests
    assert request.method == "POST"
    assert str(request.url) == f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    assert json.loads(request.content) == {
        "chat_id": CHAT_ID,
        "text": "Hello",
        "parse_mode": "HTML",
        "disable_notification": False,
        "link_preview_options": {"is_disabled": True},
        "reply_markup": {"inline_keyboard": [[{"text": "Open", "url": "https://example.com"}]]},
    }


@pytest.mark.parametrize(
    "temporary",
    [
        failure(500),
        httpx2.Response(502, text="<html>Bad gateway</html>"),
        httpx2.Response(200, text="not JSON"),
        httpx2.ConnectError("refused"),
        httpx2.ReadTimeout("slow"),
    ],
)
async def test_temporary_failures_are_retried(temporary: httpx2.Response | Exception) -> None:
    fake = FakeTelegram(temporary, temporary, OK)
    await fake.client.send(MESSAGE)
    assert len(fake.requests) == 3


async def test_backoff_grows_until_attempts_run_out() -> None:
    fake = FakeTelegram(*[failure(503, "Unavailable")] * 5)
    with pytest.raises(TelegramError, match="HTTP 503: Unavailable"):
        await fake.client.send(MESSAGE)
    assert len(fake.requests) == 5
    for delay, ceiling in zip(fake.sleeps, [0.5, 1, 2, 4], strict=True):
        assert ceiling / 2 <= delay <= ceiling


@pytest.mark.parametrize(
    ("status", "error"),
    [(400, MessageRejectedError), (401, TelegramError), (403, TelegramError)],
)
async def test_permanent_failures_are_not_retried(status: int, error: type[TelegramError]) -> None:
    fake = FakeTelegram(failure(status, "Denied"))
    with pytest.raises(error, match=f"HTTP {status}: Denied") as raised:
        await fake.client.send(MESSAGE)
    assert type(raised.value) is error
    assert fake.sleeps == []


async def test_waits_as_long_as_telegram_asks() -> None:
    fake = FakeTelegram(failure(429, retry_after=3), OK)
    await fake.client.send(MESSAGE)
    [delay] = fake.sleeps
    assert 3 < delay <= 3.5


async def test_gives_up_at_once_when_the_wait_is_too_long() -> None:
    fake = FakeTelegram(failure(429, retry_after=60))
    with pytest.raises(RateLimitedError) as raised:
        await fake.client.send(MESSAGE)
    assert raised.value.retry_after == 60
    assert fake.sleeps == []


async def test_rate_limit_without_a_wait() -> None:
    fake = FakeTelegram(httpx2.Response(429), OK)
    await fake.client.send(MESSAGE)
    assert fake.sleeps[0] > 1


async def test_delivery_has_a_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    async def hang(_request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(60)
        return OK

    monkeypatch.setattr(telegram, "DELIVERY_TIMEOUT", 0.01)
    client = TelegramClient(Settings(), transport=httpx2.MockTransport(hang))
    with pytest.raises(TelegramError, match="timed out"):
        await client.send(MESSAGE)


@pytest.mark.parametrize(
    "make_error",
    [
        lambda url: httpx2.ConnectError(f"cannot connect to {url}"),
        lambda url: httpx2.ReadTimeout(f"timed out reading {url}"),
    ],
)
async def test_token_is_never_logged(
    make_error: Callable[[str], Exception], caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeTelegram(*[make_error(f"https://api.telegram.org/bot{BOT_TOKEN}")] * 5)
    with pytest.raises(TelegramError) as raised:
        await fake.client.send(MESSAGE)
    assert "retrying" in caplog.text
    assert BOT_TOKEN not in caplog.text
    assert BOT_TOKEN not in str(raised.value)
