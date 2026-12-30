"""Settings, which are read only from environment variables."""

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BeforeValidator, Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

TOPIC_PATTERN = r"^[-_A-Za-z0-9]{1,64}$"


def _check_bot_token(value: SecretStr) -> SecretStr:
    if not re.fullmatch(r"\d+:[-_A-Za-z0-9]+", value.get_secret_value()):
        msg = "must look like 123456:ABC-DEF"
        raise ValueError(msg)
    return value


def _split_topics(value: object) -> object:
    if not isinstance(value, str):
        return value
    return [topic.strip() for topic in value.split(",") if topic.strip()]


type Topic = Annotated[str, Field(pattern=TOPIC_PATTERN)]


class Settings(BaseSettings):
    # Validation errors are logged at startup, so they must not include the values.
    model_config = SettingsConfigDict(frozen=True, hide_input_in_errors=True)

    telegram_bot_token: Annotated[SecretStr, AfterValidator(_check_bot_token)]
    telegram_chat_id: str = Field(pattern=r"^(-?\d+|@\w+)$")
    telegram_api_url: HttpUrl = HttpUrl("https://api.telegram.org")

    # A blank value is an error rather than "no authentication", so that a missing secret in a
    # deployment can't silently open the service to everyone.
    auth_token: Annotated[SecretStr, Field(min_length=1)] | None = None
    # A hard-to-guess topic can serve as a password, so topics are kept out of the repr too.
    allowed_topics: Annotated[
        Annotated[frozenset[Topic], Field(min_length=1)] | None,
        NoDecode,
        BeforeValidator(_split_topics),
    ] = Field(default=None, repr=False)

    port: int = Field(default=8080, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
