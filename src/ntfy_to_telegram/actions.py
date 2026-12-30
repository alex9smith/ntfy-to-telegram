"""Action buttons, and the short text format that ntfy has for them in headers.

The format is described at https://docs.ntfy.sh/publish/#action-buttons.
"""

import re
import secrets
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    TypeAdapter,
    model_validator,
)

# One "key=value" or "value" section, up to and including the separator after it.
_SECTION = re.compile(
    r"""
    \s* (?: (?P<key>[-.\w]+) \s*=\s* )?
    (?:
        "(?P<double>(?:\\"|[^"])*)"
      | '(?P<single>(?:\\'|[^'])*)'
      | (?P<plain>[^\s,;"'][^,;]*)?
    )
    \s* (?P<end>[,;]|\Z)
    """,
    re.VERBOSE,
)


def _lower(value: object) -> object:
    return value.lower() if isinstance(value, str) else value


class Action(BaseModel):
    id: str = Field(default_factory=lambda: secrets.token_hex(5), description="Set by the server.")
    action: Annotated[Literal["view", "http", "broadcast", "copy"], BeforeValidator(_lower)] = (
        Field(description="Only `view` and `copy` become buttons in Telegram.")
    )
    label: str = Field(min_length=1)
    clear: bool = False
    url: str | None = Field(default=None, description="Required by `view` and `http`.")
    value: str | None = Field(default=None, description="Required by `copy`.")
    method: str | None = None
    headers: dict[str, str] | None = None
    body: str | None = None
    intent: str | None = None
    extras: dict[str, str] | None = None

    @model_validator(mode="after")
    def _check_required_fields(self) -> Self:
        if self.action in {"view", "http"} and not self.url:
            msg = f"parameter 'url' is required for action '{self.action}'"
            raise ValueError(msg)
        if self.action == "copy" and not self.value:
            msg = "parameter 'value' is required for action 'copy'"
            raise ValueError(msg)
        return self


_JSON_ACTIONS = TypeAdapter(list[dict[str, object]])


def parse_actions(text: str) -> list[dict[str, object]]:
    """Read the value of an Actions header, without validating the actions in it."""
    text = text.strip()
    if text.startswith("["):
        return _JSON_ACTIONS.validate_json(text)

    actions: list[dict[str, object]] = []
    sections: list[tuple[str | None, str]] = []
    position = 0
    while position < len(text):
        match = _SECTION.match(text, position)
        if match is None:
            msg = f"unexpected text at position {position}"
            raise ValueError(msg)
        sections.append((match["key"], _value(match)))
        position = match.end()
        if match["end"] != ",":
            actions.append(_build_action(sections))
            sections = []
    if sections:  # The text ended with a comma.
        actions.append(_build_action(sections))
    return actions


def _value(match: re.Match[str]) -> str:
    if match["double"] is not None:
        return match["double"].replace('\\"', '"')
    if match["single"] is not None:
        return match["single"].replace("\\'", "'")
    return (match["plain"] or "").strip()


def _build_action(sections: list[tuple[str | None, str]]) -> dict[str, object]:
    action: dict[str, object] = {}
    maps: dict[str, dict[str, str]] = {"headers": {}, "extras": {}}
    for index, (given_key, value) in enumerate(sections):
        key = given_key or _positional_key(index, str(action.get("action", "")), value)
        group, _, name = key.partition(".")
        if group in maps and name:
            maps[group][name] = value
        elif key.lower() in Action.model_fields and key.lower() not in {"id", *maps}:
            action[key.lower()] = value
        else:
            msg = f"key '{key}' unknown"
            raise ValueError(msg)
    return action | {group: entries for group, entries in maps.items() if entries}


def _positional_key(index: int, action: str, value: str) -> str:
    match index, action.lower():
        case 0, _:
            return "action"
        case 1, _:
            return "label"
        case 2, "view" | "http":
            return "url"
        case 2, "copy":
            return "value"
        case _:
            msg = f"term '{value}' unknown"
            raise ValueError(msg)
