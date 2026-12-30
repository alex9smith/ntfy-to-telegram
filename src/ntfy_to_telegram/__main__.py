"""The command line: runs the server, or checks the health of a running one."""

import os
import sys
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException


def healthcheck() -> int:
    """Return 0 if the server in this container is healthy, since the image has no curl."""
    connection = HTTPConnection("127.0.0.1", int(os.environ.get("PORT", "8080")), timeout=3)
    try:
        connection.request("GET", "/v1/health")
        return 0 if connection.getresponse().status == HTTPStatus.OK else 1
    except OSError, HTTPException:
        return 1
    finally:
        connection.close()


def main() -> None:
    if sys.argv[1:] == ["healthcheck"]:
        sys.exit(healthcheck())
    # Imported here to keep the health check, which runs often, quick.
    from ntfy_to_telegram.server import serve  # noqa: PLC0415

    sys.exit(serve())


if __name__ == "__main__":
    main()
