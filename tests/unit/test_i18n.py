"""Fluent catalogues: uz text unchanged; all languages share keys and variables."""

import re
from pathlib import Path

import pytest

from telegram_modbot.i18n import LOCALES, t

ROOT = Path(__file__).resolve().parents[2] / "src" / "telegram_modbot" / "i18n" / "locales"
USER = "<a href='tg://user?id=1'>x</a>"


def _keys(lang: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted((ROOT / lang).glob("*.ftl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"^([a-z][a-z0-9-]*) =", line)
            if match:
                found[match.group(1)] = set(re.findall(r"\$(\w+)", line))
    return found


def test_every_language_has_the_same_keys_and_variables() -> None:
    reference = _keys("uz")
    assert reference, "uz catalogue is empty"
    for lang in LOCALES:
        assert _keys(lang) == reference, lang


@pytest.mark.parametrize(
    ("key", "args", "expected"),
    [
        (
            "ban-nsfw-chat",
            {"user": USER},
            f"🚫 {USER} 18+ NSFW kontent aniqlandi! Xabar o‘chirildi va ban qilindi.",
        ),
        (
            "ban-scam-chat",
            {"user": USER},
            f"🚫 {USER} shubhali scam kontent aniqlangani uchun xabar o‘chirildi va ban qilindi.",
        ),
        (
            "warn-repeat-chat",
            {"user": USER, "reason": "repeat_warn:5 in 600s"},
            f"⚠️ {USER} bir xil shubhali xabarni takrorlamang. Ogohlantirildingiz. "
            "(reason: repeat_warn:5 in 600s)",
        ),
    ],
)
def test_uz_text_is_the_original_text(key: str, args: dict[str, str], expected: str) -> None:
    assert t(key, "uz", **args) == expected


def test_unknown_language_falls_back_to_uz() -> None:
    assert t("ban-nsfw-chat", "xx", user="u") == t("ban-nsfw-chat", "uz", user="u")


def test_unknown_key_is_an_error() -> None:
    with pytest.raises(KeyError):
        t("no-such-key", "uz")
