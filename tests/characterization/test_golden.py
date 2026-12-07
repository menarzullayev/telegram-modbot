"""Golden values from the original main.py (origin/master), via the adapter."""

import pytest

from tests.characterization.adapter import load

T = load()

SAMPLES = [
    "",
    "hello",
    "Pishi v LS",
    "t.me/tonplay baccarat 250k",
    "18+ porn NSFW",
    "курьер доставка 123",
    "ВЫИГРАЛ лотерея",
    "https://a.b/c 42 mm",
    "x" * 300,
]
SCAM_EXPECTED = [
    (0.0, []),
    (0.0, []),
    (0.0, []),
    (0.8, ["bad_domain", "gambling"]),
    (0.25, ["18plus_hint"]),
    (0.2, ["delivery"]),
    (0.3, ["gambling"]),
    (0.0, []),
    (0.0, []),
]
FINGERPRINT_EXPECTED = [
    "da39a3ee5e6b4b0d3255bfef95601890afd80709",
    "aaf4c61ddcc5e8a2dabede0f3b482cd9aea9434d",
    "ea8a3c5898e3b3449ac2143ab359b7aad17e429c",
    "b05784a724a2121b152cf9058578c010dcfe22c7",
    "3918c0877103c4800d286dc4f14a30bfcc25c12e",
    "f971ca3164b90c8709c3ceac1f3827cab13c4a98",
    "4ba3a9a368573fff4eba247a094846ebfb0046f9",
    "52089e909664367a45cb29c06616ef4cb940a2bd",
    "ceb2821639c4b6dcb10bce0e522ca2e608ce056d",
]


@pytest.mark.parametrize(("text", "expected"), list(zip(SAMPLES, SCAM_EXPECTED, strict=True)))
def test_scam_score_matches_original(text: str, expected: tuple[float, list[str]]) -> None:
    score, hits = T["scam_score_and_hits"](text)
    assert (score, hits) == expected


@pytest.mark.parametrize(
    ("text", "expected"), list(zip(SAMPLES, FINGERPRINT_EXPECTED, strict=True))
)
def test_fingerprint_matches_original(text: str, expected: str) -> None:
    assert T["_fingerprint"](text) == expected


@pytest.mark.parametrize(
    ("raw", "seconds"),
    [("10m", 600), ("2h", 7200), ("1d", 86400), ("bad", None), ("", None), ("30s", 30)],
)
def test_duration_matches_original(raw: str, seconds: int | None) -> None:
    assert T["parse_duration"](raw) == seconds
