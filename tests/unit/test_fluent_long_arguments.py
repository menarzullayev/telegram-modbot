"""fluent.runtime 0.4.0 renders an argument longer than 2500 characters as an error.

The limit is lifted in telegram_modbot/i18n (the module that builds the bundles). Decision 0007.16.
"""

import importlib

from fluent.runtime import FluentBundle, FluentResource


def test_a_6000_character_argument_renders_complete() -> None:
    importlib.import_module("telegram_modbot.i18n")  # importing the module applies the limit
    bundle = FluentBundle(["uz"], use_isolating=False)
    bundle.add_resource(FluentResource("long-value = { $value }"))
    value = "a" * 6000
    message = bundle.get_message("long-value")
    assert message is not None
    assert message.value is not None
    rendered, errors = bundle.format_pattern(message.value, {"value": value})
    assert not errors
    assert rendered == value
