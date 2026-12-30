"""Runs a built image against a fake Telegram, and checks that a message gets through.

Usage: python -m scripts.check_image IMAGE
"""

import json
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from queue import Queue
from threading import Thread
from urllib.request import Request, urlopen

TOKEN = "1:fake"  # noqa: S105 # Not a real token.
START_TIMEOUT = 30
STOP_TIMEOUT = 8  # Docker kills a container that takes 10 seconds to stop.

received: Queue[tuple[str, dict[str, object]]] = Queue()


class FakeTelegram(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        received.put((self.path, json.loads(body)))
        response = b'{"ok": true, "result": {}}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


def docker(*args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["docker", *args],  # noqa: S607
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


def check(condition: object, problem: str) -> None:
    if not condition:
        sys.exit(f"FAILED: {problem}")


def check_container(container: str) -> None:
    deadline = time.monotonic() + START_TIMEOUT
    while (health := docker("inspect", "-f", "{{.State.Health.Status}}", container)) != "healthy":
        check(time.monotonic() < deadline, f"the container is {health}")
        time.sleep(0.5)

    port = docker("port", container, "8080/tcp").splitlines()[0].rpartition(":")[2]
    request = Request(  # It's an HTTP URL.
        f"http://127.0.0.1:{port}/alerts",
        data="It works 🎉".encode(),
        headers={"Title": "Test", "Tags": "tada"},
    )
    with urlopen(request, timeout=10) as response:  # noqa: S310
        check(json.load(response)["message"] == "It works 🎉", "the response is wrong")
    path, message = received.get(timeout=1)
    check(path == f"/bot{TOKEN}/sendMessage", "the wrong Telegram method was called")
    check(message["text"] == "<b>🎉 Test</b>\nIt works 🎉", f"the message is {message}")

    start = time.monotonic()
    docker("stop", container)
    check(time.monotonic() - start < STOP_TIMEOUT, "the container didn't stop when asked")


def main() -> None:
    server = HTTPServer(("0.0.0.0", 0), FakeTelegram)  # noqa: S104 # Containers must reach it.
    Thread(target=server.serve_forever, daemon=True).start()
    container = docker(
        *("run", "--detach", "--read-only", "--cap-drop=ALL", "--publish=127.0.0.1::8080"),
        *("--security-opt=no-new-privileges", "--add-host=host.docker.internal:host-gateway"),
        *("--env", f"TELEGRAM_BOT_TOKEN={TOKEN}", "--env", "TELEGRAM_CHAT_ID=1"),
        *("--env", f"TELEGRAM_API_URL=http://host.docker.internal:{server.server_port}"),
        sys.argv[1],
    )
    try:
        check_container(container)
    finally:
        print(docker("logs", container))  # noqa: T201
        docker("rm", "--force", container)
    print("The image works")  # noqa: T201


if __name__ == "__main__":
    main()
