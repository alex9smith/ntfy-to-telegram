"""Writes openapi.json, the API's specification. Run it after changing the API."""

import json
from pathlib import Path

from pydantic import SecretStr

from ntfy_to_telegram.app import create_app
from ntfy_to_telegram.config import Settings

PATH = Path(__file__).parent.parent / "openapi.json"


def render_openapi() -> str:
    settings = Settings(telegram_bot_token=SecretStr("1:placeholder"), telegram_chat_id="1")
    return json.dumps(create_app(settings).openapi(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    PATH.write_text(render_openapi(), encoding="utf-8")
