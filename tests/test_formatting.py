import pytest

from ntfy_to_telegram.formatting import markdown_to_html, render
from ntfy_to_telegram.message import Message, PublishRequest, create_message
from ntfy_to_telegram.telegram import Button, CopyText, LinkPreview


def message(**values: object) -> Message:
    return create_message(PublishRequest.model_validate({"topic": "alerts", **values}))


def buttons(sent: Message) -> list[Button]:
    keyboard = render(sent).rich.reply_markup
    return [button for row in keyboard.inline_keyboard for button in row] if keyboard else []


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def test_plain_message() -> None:
    rich = render(message(message="Disk <90%> & rising")).rich
    assert rich.text == "Disk &lt;90%&gt; &amp; rising"
    assert rich.parse_mode == "HTML"
    assert rich.disable_notification is False
    assert rich.link_preview_options == LinkPreview(is_disabled=True)
    assert rich.reply_markup is None


def test_title_and_tags() -> None:
    sent = message(message="Full", title="Disk <1>", tags=["warning", "nas", "tada", "sda"])
    rendered = render(sent)
    assert rendered.rich.text == "<b>⚠️ 🎉 Disk &lt;1&gt;</b>\nFull\n\nTags: nas, sda"
    assert rendered.plain.text == "⚠️ 🎉 Disk <1>\nFull\n\nTags: nas, sda"
    assert rendered.plain.parse_mode is None


def test_emojis_go_before_the_message_without_a_title() -> None:
    assert render(message(message="Full", tags=["warning"])).rich.text == "⚠️ Full"


@pytest.mark.parametrize(
    ("priority", "silent", "text"),
    [
        (None, False, "Hi"),
        (1, True, "Hi"),
        (2, True, "Hi"),
        (3, False, "Hi"),
        (4, False, "❗ Hi"),
        (5, False, "‼️ Hi"),
    ],
)
def test_priority(priority: int | None, text: str, *, silent: bool) -> None:
    rendered = render(message(message="Hi", priority=priority))
    for sent in rendered:
        assert sent.disable_notification is silent
        assert sent.text == text


def test_click_and_actions_become_buttons() -> None:
    sent = message(
        message="Hi",
        click="https://example.com/a",
        actions=[
            {"action": "view", "label": "Logs", "url": "https://example.com/logs"},
            {"action": "copy", "label": "Copy code", "value": "1234"},
            {"action": "http", "label": "Restart", "url": "https://example.com/restart"},
        ],
    )
    assert render(sent).rich.text == "Hi"
    assert buttons(sent) == [
        Button(text="Open", url="https://example.com/a"),
        Button(text="Logs", url="https://example.com/logs"),
        Button(text="Copy code", copy_text=CopyText(text="1234")),
    ]
    plain = render(sent).plain
    assert plain.reply_markup is None
    assert plain.text == (
        "Hi\n\nOpen: https://example.com/a\nLogs: https://example.com/logs\nCopy code: 1234"
    )


@pytest.mark.parametrize(
    "url", ["http://server:8080/x", "mailto:me@example.com", "http://[broken", "geo:1,2"]
)
def test_links_that_cannot_be_buttons_are_written_out(url: str) -> None:
    sent = message(message="Hi", click=url)
    assert buttons(sent) == []
    assert render(sent).rich.text == f"Hi\n\nOpen: {url}"


def test_telegram_links_can_be_buttons() -> None:
    url = "tg://resolve?domain=example"
    assert buttons(message(click=url)) == [Button(text="Open", url=url)]


def test_long_copy_values_are_written_out() -> None:
    sent = message(message="Hi", actions=[{"action": "copy", "label": "Key", "value": "k" * 257}])
    assert buttons(sent) == []
    assert render(sent).rich.text.endswith("Key: " + "k" * 257)


def test_attachment_is_linked_and_previewed() -> None:
    sent = message(message="Motion", attach="https://example.com/cam/front%20door.jpg")
    rich = render(sent).rich
    assert rich.text == "Motion\n\n📎 front door.jpg: https://example.com/cam/front%20door.jpg"
    assert rich.link_preview_options == LinkPreview(url="https://example.com/cam/front%20door.jpg")


@pytest.mark.parametrize("text", ["x" * 5000, "🎉" * 3000, "x" + "🎉" * 3000])
def test_long_messages_are_truncated(text: str) -> None:
    rendered = render(message(message=text, title="T" * 1024, tags=["nas"]))
    assert units(rendered.plain.text) <= 4096
    assert units(rendered.plain.text) > 4080
    assert "… [truncated]\n\nTags: nas" in rendered.plain.text


def test_longest_message_without_extras_is_not_truncated() -> None:
    assert render(message(message="x" * 4000)).plain.text == "x" * 4000


def test_oversized_links_are_dropped() -> None:
    url = "https://example.com/" + "x" * 2000
    assert render(message(message="Hi", click=url, tags=["nas"])).plain.text == "Hi\n\nTags: nas"


@pytest.mark.parametrize(
    ("markdown", "html"),
    [
        ("**bold** and __bold__", "<b>bold</b> and <b>bold</b>"),
        ("*it* and _it_ and ~~no~~", "<i>it</i> and <i>it</i> and <s>no</s>"),
        ("# Title\ntext", "<b>Title</b>\ntext"),
        ("- one\n  * two", "• one\n  • two"),
        ("`a * b * <c>`", "<code>a * b * &lt;c&gt;</code>"),
        ("```sh\nrm -- *_x_*\n```\nend", "<pre>rm -- *_x_*</pre>\nend"),
        (
            '[a **b**](https://example.com/_x_?q="1"&r=2)',
            '<a href="https://example.com/_x_?q=&quot;1&quot;&amp;r=2">a <b>b</b></a>',
        ),
        ("**see [x](https://e.com)**", '<b>see <a href="https://e.com">x</a></b>'),
        ("snake_case_name and 2 * 3 * 4", "snake_case_name and 2 * 3 * 4"),
        ("[x](javascript:alert) **open", "[x](javascript:alert) **open"),
        ("a < b & c", "a &lt; b &amp; c"),
    ],
)
def test_markdown(markdown: str, html: str) -> None:
    assert markdown_to_html(markdown) == html


def test_markdown_is_only_converted_when_asked() -> None:
    assert render(message(message="**x**")).rich.text == "**x**"
    rendered = render(message(message="**x**", markdown=True))
    assert rendered.rich.text == "<b>x</b>"
    assert rendered.plain.text == "**x**"
