"""Messages as ntfy defines them: what a publisher can send, and what it gets back."""

import binascii
import re
import secrets
import string
import time
from email.errors import HeaderParseError
from email.header import decode_header, make_header
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Annotated, Literal, NamedTuple
from urllib.parse import unquote, urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from ntfy_to_telegram.actions import Action, parse_actions
from ntfy_to_telegram.config import TOPIC_PATTERN
from ntfy_to_telegram.errors import NtfyError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from starlette.datastructures import Headers, QueryParams

DEFAULT_MESSAGE = "triggered"
MESSAGE_ID_LENGTH = 12
MESSAGE_ID_ALPHABET = string.ascii_letters + string.digits

PRIORITIES = {"min": 1, "low": 2, "default": 3, "high": 4, "max": 5, "urgent": 5}
# Browsers and proxies send an unrelated "Priority" header (RFC 9218), such as "u=1, i".
HTTP_PRIORITY = re.compile(r"(u=\d+|i(=\?[01])?)(\s*,\s*(u=\d+|i(=\?[01])?))*")


def _parse_priority(value: object) -> object:
    if not isinstance(value, str):
        return value
    name = value.strip().lower()
    return PRIORITIES.get(name, name)


def _parse_tags(value: object) -> object:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return value
    tags = [tag.strip() if isinstance(tag, str) else tag for tag in value]
    return [tag for tag in tags if tag != ""]


def _parse_actions(value: object) -> object:
    return parse_actions(value) if isinstance(value, str) else value


def _check_tags_size(tags: list[str]) -> list[str]:
    if sum(len(tag.encode()) for tag in tags) > 512:  # noqa: PLR2004 # ntfy's limit.
        msg = "tags are too large"
        raise ValueError(msg)
    return tags


def _refuse(_value: str) -> str:
    msg = "not supported"
    raise ValueError(msg)


HttpAddress = Annotated[str, Field(pattern=r"^https?://")]
Unsupported = Annotated[
    str, AfterValidator(_refuse), Field(description="Not supported. Requests that set it fail.")
]


class PublishRequest(BaseModel):
    """What a publisher can set, whether by JSON, headers or query parameters."""

    # Values that can't be honoured are refused, but as in ntfy, unknown fields are ignored.
    model_config = ConfigDict(extra="ignore", title="PublishRequest")

    topic: str = Field(pattern=TOPIC_PATTERN, examples=["alerts"])
    message: str = Field(default="", description="`triggered` if empty.")
    title: str | None = Field(default=None, max_length=1024, description="Shown in bold.")
    priority: Annotated[int, Field(ge=1, le=5), BeforeValidator(_parse_priority)] | None = Field(
        default=None,
        description="From 1 (min) to 5 (max). 1 and 2 are delivered silently.",
    )
    tags: Annotated[list[str], BeforeValidator(_parse_tags), AfterValidator(_check_tags_size)] = (
        Field(default=[], description="Emoji short codes become emojis.")
    )
    markdown: bool = Field(default=False, description="Format the message as Markdown.")
    click: str | None = Field(default=None, description="A URL to open, shown as a button.")
    actions: Annotated[list[Action], Field(max_length=3), BeforeValidator(_parse_actions)] = Field(
        default=[], description="Up to three. `view` and `copy` become buttons."
    )
    attach: HttpAddress | None = Field(default=None, description="The URL of a file to link to.")
    filename: str | None = Field(default=None, description="A name for the file in `attach`.")
    icon: HttpAddress | None = Field(default=None, description="Accepted, but not shown.")
    sequence_id: str | None = Field(
        default=None,
        pattern=TOPIC_PATTERN,
        description="Returned, but an update arrives as a new message.",
    )
    delay: Unsupported | None = None
    email: Unsupported | None = None
    call: Unsupported | None = None
    template: Unsupported | None = None

    @model_validator(mode="before")
    @classmethod
    def _drop_empty_values(cls, data: object) -> object:
        """Treat empty values as unset, as ntfy does."""
        if not isinstance(data, dict):
            return data
        return {key: value for key, value in data.items() if value or key == "topic"}


# ntfy's code and description for an invalid value in each field.
_FIELD_ERRORS = {
    "topic": (40009, "invalid request: topic invalid"),
    "title": (40057, "invalid request: title is too large"),
    "priority": (40007, "invalid priority parameter"),
    "tags": (40058, "invalid request: tags are too large"),
    "actions": (40018, "invalid request: actions invalid"),
    "attach": (40013, "invalid request: attachment URL is invalid"),
    "icon": (40021, "invalid request: icon URL is invalid"),
    "sequence_id": (40049, "invalid request: sequence ID invalid"),
    "delay": (40000, "invalid request: scheduled delivery is not supported"),
    "email": (40001, "e-mail notifications are not enabled"),
    "call": (40032, "invalid request: calling is disabled"),
    "template": (40000, "invalid request: templates are not supported"),
}
_JSON_ERROR = (40017, "invalid request: request body must be message JSON")


def _to_ntfy_error(error: ValidationError) -> NtfyError:
    detail = error.errors(include_url=False, include_input=False)[0]
    location = detail["loc"]
    if detail["type"].endswith("_type") and location[:1] != ("actions",):
        return NtfyError(*_JSON_ERROR)  # Only JSON can have a value of the wrong type.
    code, description = _FIELD_ERRORS.get(str(location[0]) if location else "", _JSON_ERROR)
    if code == _FIELD_ERRORS["actions"][0]:
        description = f"{description}; {detail['msg']}"
    return NtfyError(code, description)


class Parameter(NamedTuple):
    """A field that can be set by header or query parameter, under any of several names."""

    field: str
    names: tuple[str, ...]


# The first two names are the documented header and query parameter.
PARAMETERS = (
    Parameter("message", ("x-message", "message", "m")),
    Parameter("title", ("x-title", "title", "t")),
    Parameter("priority", ("x-priority", "priority", "prio", "p")),
    Parameter("tags", ("x-tags", "tags", "tag", "ta")),
    Parameter("markdown", ("x-markdown", "markdown", "md")),
    Parameter("click", ("x-click", "click")),
    Parameter("actions", ("x-actions", "actions", "action")),
    Parameter("attach", ("x-attach", "attach", "a")),
    Parameter("filename", ("x-filename", "filename", "file", "f")),
    Parameter("icon", ("x-icon", "icon")),
    Parameter("sequence_id", ("x-sequence-id", "sequence-id", "sid")),
    Parameter("delay", ("x-delay", "delay", "x-at", "at", "x-in", "in")),
    Parameter("email", ("x-email", "email", "x-e-mail", "e-mail", "mail", "e")),
    Parameter("call", ("x-call", "call")),
    Parameter("template", ("x-template", "template", "tpl")),
)


def _decode_header(name: str, value: str) -> str:
    # Clients send UTF-8, while servers decode headers as Latin-1.
    value = value.encode("latin-1").decode(errors="replace").strip()
    if name == "priority" and HTTP_PRIORITY.fullmatch(value):
        return ""
    if "=?" in value:
        try:
            decoded = str(make_header(decode_header(value))).strip()
        except HeaderParseError, LookupError, UnicodeError, binascii.Error:
            return value
        # Some charsets can produce surrogates, which can't be sent on.
        return decoded.encode(errors="replace").decode()
    return value


def _read_parameter(parameter: Parameter, headers: Headers, query: QueryParams) -> str:
    for name in parameter.names:
        if value := _decode_header(name, headers.get(name, "")):
            return value
    for name in parameter.names:
        if value := query.get(name, "").strip():
            return value
    return ""


def request_from_parameters(
    topic: str, body: bytes, headers: Headers, query: QueryParams, sequence_id: str | None = None
) -> PublishRequest:
    """Read a message whose text is the body, and whose other fields are parameters."""
    values: dict[str, object] = {
        parameter.field: _read_parameter(parameter, headers, query) for parameter in PARAMETERS
    }
    values["topic"] = topic
    values["message"] = str(values["message"]).replace("\\n", "\n")
    values["markdown"] = str(values["markdown"]).lower() in {"1", "yes", "true"} or (
        headers.get("content-type", "").partition(";")[0].strip().lower() == "text/markdown"
    )
    if sequence_id is not None:
        values["sequence_id"] = sequence_id
    if body:
        try:
            values["message"] = body.decode()
        except UnicodeDecodeError:
            raise NtfyError(40011, "invalid request: message must be UTF-8 encoded") from None
    return _validate(values)


def request_from_json(body: bytes) -> PublishRequest:
    try:
        return PublishRequest.model_validate_json(body)
    except ValidationError as error:
        raise _to_ntfy_error(error) from None


def _validate(values: Mapping[str, object]) -> PublishRequest:
    try:
        return PublishRequest.model_validate(values)
    except ValidationError as error:
        raise _to_ntfy_error(error) from None


class Attachment(BaseModel):
    name: str
    url: str


class Message(BaseModel):
    """A published message, as ntfy returns it. Fields that aren't set are left out."""

    id: str
    sequence_id: str | None = None
    time: int = Field(description="Unix time in seconds.")
    event: Literal["message"] = "message"
    topic: str
    title: str | None = None
    message: str
    priority: int | None = None
    tags: list[str] | None = None
    click: str | None = None
    icon: str | None = None
    actions: list[Action] | None = None
    attachment: Attachment | None = None
    content_type: Literal["text/markdown"] | None = None


def create_message(request: PublishRequest) -> Message:
    attachment = _create_attachment(request)
    text = request.message.replace("\0", "").strip()
    if not text:
        text = f"You received a file: {attachment.name}" if attachment else DEFAULT_MESSAGE
    return Message(
        id="".join(secrets.choice(MESSAGE_ID_ALPHABET) for _ in range(MESSAGE_ID_LENGTH)),
        sequence_id=request.sequence_id,
        time=int(time.time()),
        topic=request.topic,
        title=(request.title or "").strip() or None,
        message=text,
        priority=request.priority,
        tags=request.tags or None,
        click=request.click,
        icon=request.icon,
        actions=request.actions or None,
        attachment=attachment,
        content_type="text/markdown" if request.markdown else None,
    )


def _create_attachment(request: PublishRequest) -> Attachment | None:
    if request.attach is None:
        if request.filename is not None:
            # The body is a file to host, which only a full ntfy server can do.
            raise NtfyError(40014, "invalid request: attachments not allowed")
        return None
    try:
        path = unquote(urlsplit(request.attach).path)
    except ValueError:
        raise NtfyError(*_FIELD_ERRORS["attach"]) from None
    return Attachment(
        name=request.filename or PurePosixPath(path).name or "attachment", url=request.attach
    )
