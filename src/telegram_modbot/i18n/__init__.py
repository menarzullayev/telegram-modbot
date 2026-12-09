"""Fluent (.ftl) messages for uz (default), ru and en. Missing keys fall back to uz."""

from functools import cache
from pathlib import Path

from fluent.runtime import FluentBundle, resolver
from fluent.syntax import FluentParser

# fluent.runtime 0.4.0 renders arguments over 2500 characters as an error: lift the limit (0007.16).
resolver.MAX_PART_LENGTH = 1_000_000

LOCALES = ("uz", "ru", "en")
DEFAULT = "uz"
_ROOT = Path(__file__).parent / "locales"


@cache
def _bundle(lang: str) -> FluentBundle:
    # use_isolating=False: no invisible marks around placeables, so the uz text is unchanged.
    bundle = FluentBundle([lang, DEFAULT], use_isolating=False)
    for path in sorted((_ROOT / lang).glob("*.ftl")):
        bundle.add_resource(FluentParser().parse(path.read_text(encoding="utf-8")))
    return bundle


def t(key: str, lang: str = DEFAULT, **args: object) -> str:
    bundle = _bundle(lang if lang in LOCALES else DEFAULT)
    message = bundle.get_message(key)
    if message is None or message.value is None:
        raise KeyError(f"unknown message: {key}")
    value, errors = bundle.format_pattern(message.value, args)
    if errors:
        raise ValueError(f"message {key} failed: {errors}")
    return str(value)
