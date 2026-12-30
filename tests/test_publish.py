import logging
import time
from typing import TYPE_CHECKING

import pytest

from tests.conftest import telegram_response

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from tests.conftest import FakeTelegram

ACTIONS = "view, Logs, https://example.com/logs"


def test_publish_text(client: TestClient, telegram: FakeTelegram) -> None:
    response = client.post("/alerts", content="Backup finished 🎉\n")
    assert response.status_code == 200
    body = response.json()
    assert len(body.pop("id")) == 12
    assert abs(body.pop("time") - time.time()) < 5
    assert body == {"event": "message", "topic": "alerts", "message": "Backup finished 🎉"}
    assert [message["text"] for message in telegram.messages] == ["Backup finished 🎉"]


def test_put_is_the_same_as_post(client: TestClient) -> None:
    assert client.put("/alerts", content="Hi").json()["message"] == "Hi"
    assert client.put("/", json={"topic": "alerts", "message": "Hi"}).json()["message"] == "Hi"


def test_form_content_type_is_still_text(client: TestClient) -> None:
    """Curl sends this content type with -d."""
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    response = client.post("/alerts", content="a=1&b=2", headers=headers)
    assert response.json()["message"] == "a=1&b=2"


FIELDS = {
    "title": "Disk",
    "priority": 4,
    "tags": ["warning", "nas"],
    "click": "https://example.com",
    "icon": "https://example.com/icon.png",
    "content_type": "text/markdown",
    "attachment": {"name": "log.txt", "url": "https://example.com/1"},
    "sequence_id": "disk-1",
}


@pytest.mark.parametrize(
    "names",
    [
        "X-Title X-Priority X-Tags X-Click X-Icon X-Markdown X-Attach X-Filename X-Sequence-ID",
        "Title Priority Tags Click Icon Markdown Attach Filename Sequence-ID",
        "t p ta click icon md a f sid",
    ],
)
@pytest.mark.parametrize("source", ["headers", "params"])
def test_headers_and_query_parameters(client: TestClient, names: str, source: str) -> None:
    values = [
        "Disk",
        "high",
        "warning, nas,",
        "https://example.com",
        "https://example.com/icon.png",
        "Yes",
        "https://example.com/1",
        "log.txt",
        "disk-1",
    ]
    keys = names.split() if source == "headers" else names.lower().split()
    parameters = dict(zip(keys, values, strict=True))
    if source == "headers":
        response = client.post("/alerts", content="Full", headers=parameters)
    else:
        response = client.post("/alerts", content="Full", params=parameters)
    assert response.status_code == 200
    assert response.json().items() >= FIELDS.items()


def test_publish_json(client: TestClient) -> None:
    body = {
        "topic": "alerts",
        "message": "Full",
        "title": "Disk",
        "priority": 4,
        "tags": ["warning", "nas"],
        "click": "https://example.com",
        "icon": "https://example.com/icon.png",
        "markdown": True,
        "attach": "https://example.com/1",
        "filename": "log.txt",
        "sequence_id": "disk-1",
        "actions": [{"action": "view", "label": "Logs", "url": "https://example.com/logs"}],
        "delay": "",
        "email": None,
        "cache": "no",
    }
    response = client.post("/", json=body)
    assert response.status_code == 200
    result = response.json()
    assert result.items() >= FIELDS.items()
    [action] = result["actions"]
    assert action.pop("id")
    assert action == {
        "action": "view",
        "label": "Logs",
        "url": "https://example.com/logs",
        "clear": False,
    }


@pytest.mark.parametrize("verb", ["publish", "send", "trigger"])
def test_publish_by_get(client: TestClient, telegram: FakeTelegram, verb: str) -> None:
    query = {"message": "One\\nTwo", "priority": "min", "actions": ACTIONS}
    assert client.get(f"/alerts/{verb}", params=query).json()["message"] == "One\nTwo"
    [sent] = telegram.messages
    assert sent["text"] == "One\nTwo"
    assert sent["disable_notification"] is True
    assert sent["reply_markup"] == {
        "inline_keyboard": [[{"text": "Logs", "url": "https://example.com/logs"}]]
    }


def test_sequence_in_path(client: TestClient) -> None:
    assert client.post("/alerts/job-1", content="Hi").json()["sequence_id"] == "job-1"
    assert client.post("/alerts/bad!", content="Hi").json()["code"] == 40049


@pytest.mark.parametrize("content", ["", " \n"])
def test_empty_message(client: TestClient, content: str) -> None:
    assert client.post("/alerts", content=content).json()["message"] == "triggered"
    response = client.post("/alerts", params={"attach": "https://example.com/a/b.txt"})
    assert response.json()["message"] == "You received a file: b.txt"
    response = client.post("/alerts", params={"attach": "https://example.com/"})
    assert response.json()["attachment"]["name"] == "attachment"


@pytest.mark.parametrize(
    ("header", "title"),
    [
        ("Größe 🎉".encode(), "Größe 🎉"),
        (b"=?UTF-8?B?8J+HqfCfh6o=?=", "🇩🇪"),
        (b"=?UTF-8?Q?=C3=84pfel?=", "Äpfel"),
        (b"=?nonsense?Q?x?=", "=?nonsense?Q?x?="),
        (b"=?UTF-8?B?a?=", "=?UTF-8?B?a?="),
        (b"is 1=?", "is 1=?"),
    ],
)
def test_title_encodings(client: TestClient, header: bytes, title: str) -> None:
    response = client.post("/alerts", headers=[(b"Title", header)])
    assert response.json()["title"] == title


def test_http_priority_header_is_ignored(client: TestClient) -> None:
    assert "priority" not in client.post("/alerts", headers={"Priority": "u=1, i"}).json()
    response = client.post("/alerts", headers={"Priority": "u=1, i", "X-Priority": "5"})
    assert response.json()["priority"] == 5


def test_markdown_content_type(client: TestClient, telegram: FakeTelegram) -> None:
    headers = {"Content-Type": "text/markdown; charset=utf-8"}
    client.post("/alerts", content="**Hi**", headers=headers)
    assert telegram.messages[0]["text"] == "<b>Hi</b>"


@pytest.mark.parametrize(
    ("parameters", "code"),
    [
        ({"priority": "6"}, 40007),
        ({"priority": "loud"}, 40007),
        ({"title": "x" * 1025}, 40057),
        ({"tags": "x" * 513}, 40058),
        ({"actions": "view, No URL"}, 40018),
        ({"actions": "copy, No value"}, 40018),
        ({"actions": "dance, Label"}, 40018),
        ({"actions": ";".join([ACTIONS] * 4)}, 40018),
        ({"actions": "[1]"}, 40018),
        ({"attach": "ftp://example.com"}, 40013),
        ({"attach": "http://[broken"}, 40013),
        ({"icon": "icon.png"}, 40021),
        ({"sid": "not valid"}, 40049),
        ({"filename": "local.txt"}, 40014),
        ({"delay": "30m"}, 40000),
        ({"email": "me@example.com"}, 40001),
        ({"call": "yes"}, 40032),
        ({"template": "grafana"}, 40000),
    ],
)
def test_invalid_parameters(
    client: TestClient, telegram: FakeTelegram, parameters: dict[str, str], code: int
) -> None:
    response = client.post("/alerts", params=parameters)
    assert response.status_code == 400
    body = response.json()
    assert (body["code"], body["http"]) == (code, 400)
    assert telegram.requests == []


@pytest.mark.parametrize("topic", ["has%20space", "x" * 65, "caf%C3%A9", "[[TOPIC]]"])
def test_invalid_topic(client: TestClient, topic: str) -> None:
    assert client.post(f"/{topic}", content="Hi").json()["code"] == 40009


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", 40017),
        (b"text", 40017),
        (b"[]", 40017),
        (b'{"topic": "alerts", "message": 1}', 40017),
        (b'{"topic": "alerts", "tags": {"a": 1}}', 40017),
        (b'{"topic": "alerts", "tags": [1]}', 40017),
        (b'{"topic": "alerts", "priority": 9}', 40007),
        (b'{"topic": ""}', 40009),
        (b"{}", 40009),
        (b'{"topic": "alerts", "actions": [{"action": "view"}]}', 40018),
    ],
)
def test_invalid_json(client: TestClient, content: bytes, code: int) -> None:
    response = client.post("/", content=content)
    assert response.status_code == 400
    assert response.json()["code"] == code


def test_message_must_be_utf8(client: TestClient) -> None:
    assert client.post("/alerts", content=b"\xff\xfe").json()["code"] == 40011


def test_body_size_limit(client: TestClient, telegram: FakeTelegram) -> None:
    assert client.post("/alerts", content=b"x" * 128 * 1024).status_code == 200
    response = client.post("/alerts", content=b"x" * (128 * 1024 + 1))
    assert response.status_code == 413
    assert response.json()["code"] == 41303
    assert len(telegram.requests) == 1


def test_refused_message_is_sent_again_as_plain_text(
    client: TestClient, telegram: FakeTelegram
) -> None:
    telegram.outcomes = [telegram_response(400, description="Bad Request: BUTTON_URL_INVALID")]
    response = client.post("/alerts", content="Hi <you>", headers={"Click": "https://a.b"})
    assert response.status_code == 200
    rich, plain = telegram.messages
    assert "reply_markup" in rich
    assert "reply_markup" not in plain
    assert plain["text"] == "Hi <you>\n\nOpen: https://a.b"


def test_failed_delivery(client: TestClient, telegram: FakeTelegram) -> None:
    telegram.outcomes = [telegram_response(401, description="Unauthorized")]
    response = client.post("/alerts", content="Hi")
    assert response.status_code == 502
    assert response.json()["code"] == 50201


def test_rate_limited_delivery(client: TestClient, telegram: FakeTelegram) -> None:
    telegram.outcomes = [telegram_response(429, parameters={"retry_after": 60})]
    response = client.post("/alerts", content="Hi")
    assert response.status_code == 429
    assert response.json()["code"] == 42901
    assert response.headers["Retry-After"] == "60"


def test_topics_and_credentials_are_not_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="ntfy_to_telegram")
    client.post("/secret-topic?auth=secret-auth", content="secret-text")
    assert "POST /{topic} 200" in caplog.text
    assert "secret" not in caplog.text
