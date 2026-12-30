import pytest
from pydantic import ValidationError

from ntfy_to_telegram.config import Settings
from tests.conftest import BOT_TOKEN, CHAT_ID


def test_defaults() -> None:
    settings = Settings()
    assert settings.telegram_bot_token.get_secret_value() == BOT_TOKEN
    assert settings.telegram_chat_id == CHAT_ID
    assert str(settings.telegram_api_url) == "https://api.telegram.org/"
    assert settings.auth_token is None
    assert settings.allowed_topics is None
    assert settings.port == 8080


def test_allowed_topics_are_split_on_commas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_TOPICS", "alerts, backups,")
    assert Settings().allowed_topics == {"alerts", "backups"}


@pytest.mark.parametrize("name", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"])
def test_required_variables(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)
    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TELEGRAM_BOT_TOKEN", "not-a-token"),
        ("TELEGRAM_BOT_TOKEN", "123:abc/../def"),
        ("TELEGRAM_CHAT_ID", "someone"),
        ("TELEGRAM_API_URL", "ftp://example.com"),
        ("AUTH_TOKEN", ""),
        ("ALLOWED_TOPICS", ""),
        ("ALLOWED_TOPICS", "has spaces"),
        ("PORT", "0"),
        ("LOG_LEVEL", "LOUD"),
    ],
)
def test_invalid_values(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def test_secrets_are_not_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_TOKEN", "auth-secret")
    monkeypatch.setenv("ALLOWED_TOPICS", "topic-secret")
    shown = repr(Settings())
    assert BOT_TOKEN not in shown
    assert "auth-secret" not in shown
    assert "topic-secret" not in shown


def test_secrets_are_not_shown_in_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "misplaced-secret")
    with pytest.raises(ValidationError) as error:
        Settings()
    assert "misplaced-secret" not in str(error.value)
