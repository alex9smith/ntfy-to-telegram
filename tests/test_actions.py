import pytest

from ntfy_to_telegram.actions import parse_actions


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "view, Open portal, https://example.com/?a=1&b=2",
            [{"action": "view", "label": "Open portal", "url": "https://example.com/?a=1&b=2"}],
        ),
        (
            "action=view, label=One, url=https://one.example, clear=true; copy, Two, 123456;",
            [
                {"action": "view", "label": "One", "url": "https://one.example", "clear": "true"},
                {"action": "copy", "label": "Two", "value": "123456"},
            ],
        ),
        (
            """view, "Commas, semicolons; and \\"quotes\\"", 'https://example.com/it\\'s'""",
            [
                {
                    "action": "view",
                    "label": 'Commas, semicolons; and "quotes"',
                    "url": "https://example.com/it's",
                }
            ],
        ),
        (
            "http, Close, https://example.com, method=PUT, headers.X-Key=abc, body='{\"a\": 1}'",
            [
                {
                    "action": "http",
                    "label": "Close",
                    "url": "https://example.com",
                    "method": "PUT",
                    "body": '{"a": 1}',
                    "headers": {"X-Key": "abc"},
                }
            ],
        ),
        (
            "broadcast, Photo, extras.cmd=pic, extras.camera=front",
            [
                {
                    "action": "broadcast",
                    "label": "Photo",
                    "extras": {"cmd": "pic", "camera": "front"},
                }
            ],
        ),
        ("VIEW, Größe 🎉,", [{"action": "VIEW", "label": "Größe 🎉"}]),
        ('[{"action": "view"}]', [{"action": "view"}]),
        ("", []),
    ],
)
def test_parse(text: str, expected: list[dict[str, object]]) -> None:
    assert parse_actions(text) == expected


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("view, Label, https://example.com, extra", "term 'extra' unknown"),
        ("view, Label, link=https://example.com", "key 'link' unknown"),
        ("view, Label, id=1", "key 'id' unknown"),
        ("view, headers=1", "key 'headers' unknown"),
        ('view, "never closed', "unexpected text at position 5"),
        ('view, "closed" too early', "unexpected text at position 5"),
        ("[not JSON", "Invalid JSON"),
    ],
)
def test_parse_errors(text: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        parse_actions(text)
