import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import Mock

import pytest

from ntfy_to_telegram import __main__ as cli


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


@pytest.mark.parametrize(("status", "exit_code"), [(200, 0), (503, 1)])
def test_healthcheck(monkeypatch: pytest.MonkeyPatch, status: int, exit_code: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # The name that the base class looks for.
            self.send_response(status if self.path == "/v1/health" else 404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.handle_request, daemon=True).start()
        monkeypatch.setenv("PORT", str(server.server_port))
        assert run(monkeypatch, "healthcheck") == exit_code
    assert run(monkeypatch, "healthcheck") == 1  # Nothing is listening now.
