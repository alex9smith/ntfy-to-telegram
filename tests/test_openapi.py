import json
from typing import Any

import pytest
from openapi_spec_validator import validate

from ntfy_to_telegram.message import PARAMETERS
from ntfy_to_telegram.openapi import UNSUPPORTED
from scripts.export_openapi import PATH, render_openapi


@pytest.fixture(scope="module")
def rendered() -> str:
    return render_openapi()


@pytest.fixture(scope="module")
def document(rendered: str) -> dict[str, Any]:
    return json.loads(rendered)


def test_file_is_up_to_date(rendered: str) -> None:
    assert PATH.read_text(encoding="utf-8") == rendered, (
        "Run: uv run python -m scripts.export_openapi"
    )


def test_document_is_valid(document: dict[str, Any]) -> None:
    validate(document)


@pytest.mark.parametrize("path", ["/{topic}", "/{topic}/{sequence_id}", "/{topic}/publish"])
def test_every_parameter_is_documented(document: dict[str, Any], path: str) -> None:
    for operation in document["paths"][path].values():
        documented = {
            parameter.get("$ref", "").rpartition("/")[2] for parameter in operation["parameters"]
        }
        for parameter in PARAMETERS:
            for location in ("header", "query"):
                key = f"{location}-{parameter.names[1]}"
                assert (key in documented) is (parameter.field not in UNSUPPORTED)


def test_operation_ids_are_unique(document: dict[str, Any]) -> None:
    paths = document["paths"].values()
    ids = [operation["operationId"] for path in paths for operation in path.values()]
    assert len(ids) == len(set(ids))
