"""The emoji short codes that ntfy turns into emojis, from https://github.com/github/gemoji."""

import json
from functools import cache
from importlib.resources import files


@cache
def _emojis() -> dict[str, str]:
    return json.loads(files(__package__).joinpath("emoji.json").read_text(encoding="utf-8"))


def split_tags(tags: list[str]) -> tuple[list[str], list[str]]:
    """Separate tags into emojis and the tags that aren't short codes."""
    emojis = _emojis()
    found = [emojis[tag] for tag in tags if tag in emojis]
    return found, [tag for tag in tags if tag not in emojis]
