import logging
from typing import TYPE_CHECKING
from unittest.mock import Mock

import httpx2
import pytest

from ntfy_to_telegram import __main__ as cli

if TYPE_CHECKING:
    from collections.abc import Callable


def run(monkeypatch: pytest.MonkeyPatch, *args: str) -> int | str | None:
    monkeypatch.setattr("sys.argv", ["ntfy-to-telegram", *args])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    return exit_info.value.code


def test_serve(monkeypatch: pytest.MonkeyPatch) -> None:
    server = Mock()
    monkeypatch.setattr("uvicorn.run", server)
    monkeypatch.setenv("PORT", "9000")
    assert run(monkeypatch) == 0
    assert server.call_args.kwargs["port"] == 9000
    assert server.call_args.kwargs["access_log"] is False
    assert not logging.getLogger("httpx2").isEnabledFor(logging.INFO)


@pytest.mark.parametrize(
    ("variables", "warns"),
    [({}, True), ({"AUTH_TOKEN": "secret"}, False), ({"ALLOWED_TOPICS": "alerts"}, False)],
)
def test_warns_when_open_to_anyone(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    variables: dict[str, str],
    *,
    warns: bool,
) -> None:
    monkeypatch.setattr("uvicorn.run", Mock())
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    run(monkeypatch)
    assert ("Anyone who can reach" in caplog.text) is warns


def test_invalid_settings_are_reported_without_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "misplaced-secret")
    assert run(monkeypatch) == 2
    output = capsys.readouterr().err
    assert "Invalid environment variable TELEGRAM_BOT_TOKEN: " in output
    assert "misplaced-secret" not in output


def _respond(status: int) -> Callable[..., httpx2.Response]:
    return lambda *_args, **_kwargs: httpx2.Response(status)


def _refuse(*_args: object, **_kwargs: object) -> httpx2.Response:
    msg = "refused"
    raise httpx2.ConnectError(msg)


@pytest.mark.parametrize(
    ("get", "exit_code"), [(_respond(200), 0), (_respond(503), 1), (_refuse, 1)]
)
def test_healthcheck(
    monkeypatch: pytest.MonkeyPatch, get: Callable[..., httpx2.Response], exit_code: int
) -> None:
    monkeypatch.setattr("httpx2.get", get)
    assert run(monkeypatch, "healthcheck") == exit_code
