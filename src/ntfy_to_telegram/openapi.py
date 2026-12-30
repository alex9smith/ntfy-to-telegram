"""Completes the OpenAPI document with what FastAPI can't infer.

The publish endpoints read the request themselves, because ntfy accepts each parameter under
several names. This describes them from the same definitions that they are read with.
"""

from typing import TYPE_CHECKING, Any

from ntfy_to_telegram.config import TOPIC_PATTERN
from ntfy_to_telegram.errors import ErrorResponse
from ntfy_to_telegram.message import PARAMETERS, PublishRequest

if TYPE_CHECKING:
    from fastapi import FastAPI

type Json = dict[str, Any]

UNSUPPORTED = {"delay", "email", "call", "template"}
FORMATS: dict[str, Json] = {
    "priority": {
        "type": "string",
        "enum": ["1", "2", "3", "4", "5", "min", "low", "default", "high", "max", "urgent"],
    },
    "tags": {"type": "string", "examples": ["warning,backup"]},
    "actions": {"type": "string", "examples": ["view, Open logs, https://example.com/logs"]},
    "markdown": {"type": "string", "enum": ["1", "yes", "true", "0", "no", "false"]},
}
RESPONSES = {
    400: "A parameter or the body is invalid.",
    401: "The access token is missing or wrong.",
    403: "The topic is not allowed.",
    413: "The body is larger than 128 KiB.",
    429: "Telegram's rate limit was reached. `Retry-After` says how long to wait.",
    502: "Telegram refused the message, or could not be reached after several attempts.",
}
ERRORS: dict[int | str, Json] = {
    status: {"model": ErrorResponse, "description": description}
    for status, description in RESPONSES.items()
}
TEXT_BODY: Json = {
    "requestBody": {
        "description": "The message. `triggered` is sent if it is empty.",
        "content": {"text/plain": {"schema": {"type": "string"}}},
    }
}
JSON_BODY: Json = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/PublishRequest"}}
        },
    }
}
SECURITY_SCHEMES: Json = {
    "bearer": {"type": "http", "scheme": "bearer"},
    "basic": {
        "type": "http",
        "scheme": "basic",
        "description": "The access token is the password. Any username is accepted.",
    },
    "query": {
        "type": "apiKey",
        "in": "query",
        "name": "auth",
        "description": "The value of an `Authorization` header, in URL-safe base64.",
    },
}


def complete_openapi(app: FastAPI) -> None:
    generate = app.openapi

    def openapi() -> Json:
        if app.openapi_schema is None:
            _complete(generate())
        return generate()

    app.openapi = openapi


def _complete(document: Json) -> None:
    components = document["components"]
    schema = PublishRequest.model_json_schema(ref_template="#/components/schemas/{model}Input")
    for name, definition in schema.pop("$defs").items():
        components["schemas"][f"{name}Input"] = definition
    components["schemas"]["PublishRequest"] = schema
    components["parameters"] = _parameters(schema["properties"])
    components["securitySchemes"] = SECURITY_SCHEMES
    # FastAPI adds its own validation errors, which this API never returns.
    for name in ("HTTPValidationError", "ValidationError"):
        components["schemas"].pop(name, None)

    references = [{"$ref": f"#/components/parameters/{key}"} for key in components["parameters"]]
    for path, operations in document["paths"].items():
        for operation in operations.values():
            operation["responses"].pop("422", None)
            if "publish" in operation["tags"]:
                # The empty entry is for services that are run without an access token.
                operation["security"] = [*({name: []} for name in SECURITY_SCHEMES), {}]
                if path != "/":
                    for parameter in operation["parameters"]:
                        parameter["schema"]["pattern"] = TOPIC_PATTERN  # As have sequence IDs.
                    operation["parameters"].extend(references)


def _parameters(properties: Json) -> Json:
    """Describe the header and the query parameter for each field."""
    parameters: Json = {}
    for parameter in PARAMETERS:
        if parameter.field in UNSUPPORTED:
            continue
        header, query, *_ = parameter.names
        for name, location in ((header.title(), "header"), (query, "query")):
            aliases = [alias for alias in parameter.names if alias != name.lower()]
            parameters[f"{location}-{query}"] = {
                "name": name,
                "in": location,
                "required": False,
                "description": _describe(properties[parameter.field], aliases),
                "schema": FORMATS.get(parameter.field, {"type": "string"}),
            }
    return parameters


def _describe(field: Json, aliases: list[str]) -> str:
    also = "Also accepted as " + ", ".join(f"`{alias}`" for alias in aliases) + "."
    return f"{field['description']} {also}" if "description" in field else also
