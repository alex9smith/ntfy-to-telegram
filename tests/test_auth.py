from base64 import b64encode, urlsafe_b64encode
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from ntfy_to_telegram.app import create_app
from ntfy_to_telegram.config import Settings

if TYPE_CHECKING:
    from tests.conftest import FakeTelegram

TOKEN = "tk_secret"


@pytest.fixture
def protected(telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("AUTH_TOKEN", TOKEN)
    return TestClient(create_app(Settings(), telegram.client))


def basic(username: str, password: str) -> str:
    return "Basic " + b64encode(f"{username}:{password}".encode()).decode()


@pytest.mark.parametrize(
    "authorization",
    [f"Bearer {TOKEN}", f"bearer {TOKEN}", basic("", TOKEN), basic("someone", TOKEN)],
)
def test_valid_credentials(protected: TestClient, authorization: str) -> None:
    response = protected.post("/alerts", headers={"Authorization": authorization})
    assert response.status_code == 200

    encoded = urlsafe_b64encode(authorization.encode()).decode().rstrip("=")
    assert protected.get("/alerts/publish", params={"auth": encoded}).status_code == 200


@pytest.mark.parametrize(
    "authorization",
    ["", "Bearer", "Bearer wrong", "Bearer wröng", basic("", "wrong"), "Basic a", TOKEN],
)
def test_invalid_credentials(
    protected: TestClient, telegram: FakeTelegram, authorization: str
) -> None:
    headers = [(b"Authorization", authorization.encode())]
    for response in (
        protected.post("/alerts", headers=headers),
        protected.post("/alerts/sequence", headers=headers),
        protected.post("/", headers=headers, content=b"not even JSON"),
        protected.get("/alerts/publish", headers=headers),
        protected.get("/alerts/publish", params={"auth": "a"}),
    ):
        assert response.status_code == 401
        assert response.json() == {"code": 40101, "http": 401, "error": "unauthorized"}
        assert response.headers["WWW-Authenticate"] == "Basic"
    assert telegram.requests == []


def test_health_needs_no_credentials(protected: TestClient) -> None:
    assert protected.get("/v1/health").status_code == 200


def test_only_allowed_topics(telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_TOPICS", "alerts,backups")
    client = TestClient(create_app(Settings(), telegram.client))
    assert client.post("/backups").status_code == 200
    assert client.post("/", json={"topic": "alerts"}).status_code == 200
    assert len(telegram.requests) == 2
    for response in (client.post("/other"), client.post("/", json={"topic": "other"})):
        assert response.status_code == 403
        assert response.json() == {"code": 40301, "http": 403, "error": "forbidden"}
    assert len(telegram.requests) == 2
