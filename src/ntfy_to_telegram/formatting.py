"""Turns an ntfy message into a Telegram one."""

import re
from html import escape
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urlsplit

from ntfy_to_telegram.emoji import split_tags
from ntfy_to_telegram.telegram import (
    Button,
    CopyText,
    InlineKeyboard,
    LinkPreview,
    TelegramMessage,
)

if TYPE_CHECKING:
    from ntfy_to_telegram.message import Message

# Telegram's limit, after formatting is removed. It is counted here in UTF-16 code units, as
# Telegram does for the positions of formatting, because that is never less than the characters.
MESSAGE_LIMIT = 4096
HEADER_LIMIT = 1200
FOOTER_LIMIT = 1200
COPY_LIMIT = 256
TRUNCATED = "… [truncated]"

SILENT_PRIORITY = 2
PRIORITY_MARKERS = {4: "❗", 5: "‼️"}


class RenderedMessage(NamedTuple):
    rich: TelegramMessage
    # The same content as unformatted text, for when Telegram refuses the formatting or a button.
    plain: TelegramMessage


def render(message: Message) -> RenderedMessage:
    emojis, tags = split_tags(message.tags or [])
    symbols = " ".join([*filter(None, [PRIORITY_MARKERS.get(message.priority or 0)]), *emojis])
    header = _truncate(" ".join(filter(None, [symbols, message.title])), HEADER_LIMIT)

    buttons: list[Button] = []
    details = [f"Tags: {', '.join(tags)}"] if tags else []
    if message.attachment:
        details.append(f"📎 {message.attachment.name}: {message.attachment.url}")
    plain_details = list(details)
    for label, value, button in _links(message):
        plain_details.append(f"{label}: {value}")
        if button:
            buttons.append(button)
        else:
            details.append(f"{label}: {value}")

    silent = (message.priority or 3) <= SILENT_PRIORITY
    preview = (
        LinkPreview(url=message.attachment.url)
        if message.attachment
        else LinkPreview(is_disabled=True)
    )
    body, footer = _fit(header, message.message, details)
    formatted = markdown_to_html(body) if message.content_type else escape(body, quote=False)
    title = f"<b>{escape(header, quote=False)}</b>" if message.title else header
    # Without a title, ntfy puts the emojis in front of the message.
    separator = "\n" if message.title else " "
    rich = TelegramMessage(
        text=_join(title, separator, formatted, escape(footer, quote=False)),
        parse_mode="HTML",
        disable_notification=silent,
        link_preview_options=preview,
        reply_markup=InlineKeyboard(inline_keyboard=[[button] for button in buttons])
        if buttons
        else None,
    )
    body, footer = _fit(header, message.message, plain_details)
    plain = TelegramMessage(
        text=_join(header, separator, body, footer), disable_notification=silent
    )
    return RenderedMessage(rich, plain)


def _links(message: Message) -> list[tuple[str, str, Button | None]]:
    """List the label, value and button of each link. Some values can't be a button."""
    links: list[tuple[str, str, Button | None]] = []
    if message.click:
        links.append(("Open", message.click, _url_button("Open", message.click)))
    for action in message.actions or []:
        if action.action == "view" and action.url:
            links.append((action.label, action.url, _url_button(action.label, action.url)))
        elif action.action == "copy" and action.value:
            fits = _length(action.value) <= COPY_LIMIT
            copy = Button(text=action.label, copy_text=CopyText(text=action.value))
            links.append((action.label, action.value, copy if fits else None))
        # Only ntfy's own apps can run "http" and "broadcast" actions.
    return links


def _url_button(label: str, url: str) -> Button | None:
    """Make a button, unless it's for a URL that Telegram is known to refuse."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return None
    is_web = parts.scheme in {"http", "https"} and "." in host
    return Button(text=label, url=url) if is_web or parts.scheme == "tg" else None


def _fit(header: str, body: str, details: list[str]) -> tuple[str, str]:
    """Drop details, then shorten the body, until the message is within Telegram's limit."""
    footer = ""
    for detail in details:
        candidate = f"{footer}\n{detail}" if footer else detail
        if _length(candidate) <= FOOTER_LIMIT:
            footer = candidate
    spare = MESSAGE_LIMIT - _length(header) - _length(footer) - len("\n\n\n")
    return _truncate(body, spare), footer


def _join(header: str, separator: str, body: str, footer: str) -> str:
    text = f"{header}{separator}{body}" if header else body
    return f"{text}\n\n{footer}" if footer else text


def _length(text: str) -> int:
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def _truncate(text: str, limit: int) -> str:
    if _length(text) <= limit:
        return text
    kept = text.encode("utf-16-le")[: (limit - _length(TRUNCATED)) * 2]
    return kept.decode("utf-16-le", errors="ignore").rstrip() + TRUNCATED


_VERBATIM = re.compile(
    r"```[^\n`]*\n(?P<block>.*?)\n?```"
    r"|`(?P<code>[^`\n]+)`"
    r"|\[(?P<label>[^\]\n]+)\]\((?P<url>https?://[^\s)]+)\)",
    re.DOTALL,
)
_STYLES = (
    (re.compile(r"^#{1,6}[ \t]+(.+)$", re.MULTILINE), r"<b>\1</b>"),
    (re.compile(r"^([ \t]*)[-*+][ \t]+", re.MULTILINE), r"\1• "),
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*"), r"<b>\1</b>"),
    (re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)"), r"<b>\1</b>"),
    (re.compile(r"~~(?=\S)(.+?)(?<=\S)~~"), r"<s>\1</s>"),
    (re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])"), r"<i>\1</i>"),
    (re.compile(r"(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])"), r"<i>\1</i>"),
)


def markdown_to_html(text: str) -> str:
    """Convert common Markdown to the HTML that Telegram accepts, and leave the rest as it is.

    Code and links are set aside first, so that nothing inside them is read as formatting. NUL
    marks their places, since a message can't contain it.
    """
    verbatim: list[str] = []

    def set_aside(match: re.Match[str]) -> str:
        if match["block"] is not None:
            html = f"<pre>{escape(match['block'], quote=False)}</pre>"
        elif match["code"] is not None:
            html = f"<code>{escape(match['code'], quote=False)}</code>"
        else:
            html = f'<a href="{escape(match["url"])}">{_style(match["label"])}</a>'
        verbatim.append(html)
        return f"\0{len(verbatim) - 1}\0"

    styled = _style(_VERBATIM.sub(set_aside, text))
    return re.sub(r"\0(\d+)\0", lambda match: verbatim[int(match[1])], styled)


def _style(text: str) -> str:
    html = escape(text, quote=False)
    for pattern, replacement in _STYLES:
        html = pattern.sub(replacement, html)
    return html
