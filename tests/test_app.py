from importlib.metadata import version

import pytest
from fastapi.testclient import TestClient

from ntfy_to_telegram.app import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=False)


def test_health(client: TestClient) -> None:
    response = client.get("/v1/health")
    assert response.status_code == 200
    assert response.json() == {"healthy": True}


def test_openapi_document_is_served(client: TestClient) -> None:
    assert client.get("/openapi.json").json()["info"]["version"] == version("ntfy-to-telegram")


def test_unknown_path_is_an_ntfy_error(client: TestClient) -> None:
    response = client.get("/a/b/c/d")
    assert response.status_code == 404
    assert response.json() == {"code": 40401, "http": 404, "error": "page not found"}


def test_wrong_method_is_an_ntfy_error(client: TestClient) -> None:
    response = client.delete("/v1/health")
    assert response.status_code == 405
    assert response.json() == {"code": 40500, "http": 405, "error": "method not allowed"}


def test_unexpected_error_is_an_ntfy_error() -> None:
    app = create_app()

    @app.get("/broken")
    async def broken() -> None:
        msg = "a detail that clients must not see"
        raise RuntimeError(msg)

    response = TestClient(app, raise_server_exceptions=False).get("/broken")
    assert response.status_code == 500
    assert response.json() == {"code": 50001, "http": 500, "error": "internal server error"}
