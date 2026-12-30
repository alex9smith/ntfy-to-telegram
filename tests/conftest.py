import json
from typing import TYPE_CHECKING

import httpx2
import pytest
from fastapi.testclient import TestClient

from ntfy_to_telegram.app import create_app
from ntfy_to_telegram.config import Settings
from ntfy_to_telegram.telegram import TelegramClient

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

BOT_TOKEN = "123456:test-bot-token"
CHAT_ID = "4242"

ENVIRONMENT: Mapping[str, str] = {"TELEGRAM_BOT_TOKEN": BOT_TOKEN, "TELEGRAM_CHAT_ID": CHAT_ID}


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AUTH_TOKEN", "ALLOWED_TOPICS", "TELEGRAM_API_URL", "PORT", "LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in ENVIRONMENT.items():
        monkeypatch.setenv(name, value)


def telegram_response(status: int = 200, **body: object) -> httpx2.Response:
    return httpx2.Response(status, json={"ok": status == 200, **body})


class FakeTelegram:
    """Plays back responses, and records the requests and the waits between them.

    Once there are no more responses to play back, every request succeeds.
    """

    def __init__(self, *outcomes: httpx2.Response | Exception) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx2.Request] = []
        self.sleeps: list[float] = []
        self.client = TelegramClient(
            Settings(), transport=httpx2.MockTransport(self._handle), sleep=self._sleep
        )

    @property
    def messages(self) -> list[dict[str, object]]:
        return [json.loads(request.content) for request in self.requests]

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if self.outcomes else telegram_response()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def _sleep(self, delay: float) -> None:
        self.sleeps.append(delay)


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def client(telegram: FakeTelegram) -> Iterator[TestClient]:
    with TestClient(
        create_app(Settings(), telegram.client), raise_server_exceptions=False
    ) as client:
        yield client
