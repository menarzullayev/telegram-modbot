import hashlib
import re

from pyrogram.types import Message

# ==================== Scammer (text/link) pipeline ====================
# CTO: Weighted score (global), ban high-confidence (0.65+), 3x/10m -> ban.
SCAM_BAN_THRESHOLD = 0.65


SCAM_SUSPICIOUS_THRESHOLD = 0.50


SCAM_REPEAT_COUNT = 3


SCAM_REPEAT_WINDOW_SEC = 10 * 60


SCAM_REPEAT_MIN_CHARS = 10  # "10 belgidan kam bo'lmagan"


# Weighted features (default, CTO recommendation).
SCAM_WEIGHTS = {
    # known-bad domen/URL topilsa
    "bad_domain": 0.50,
    # DM / "pishi v ls" kabi chaqiriqlar
    "dm_ls": 0.20,
    # gambling / yutqazish/выиграл
    "gambling": 0.30,
    # 18+/17+ hint
    "18plus_hint": 0.25,
    # курьер/доставка/поиск
    "delivery": 0.20,
}


# Hozirgi @scammer namunalaridan (global "known-bad").
_SCAM_BAD_DOMAIN_PATTERNS = [
    # baccarat.great-site.net
    re.compile(r"(?i)\bbaccarat\.great-site\.net\b"),
    # great-site.net umumiy
    re.compile(r"(?i)\bgreat-site\.net\b"),
    # t.me/tonplay
    re.compile(r"(?i)\bt\.me/tonplay\b"),
]


_SCAM_DM_PATTERNS = [
    re.compile(r"(?i)\bпиши\s*в\s*лс\b"),
    re.compile(r"(?i)\bпиши\s*в\s*личк(у|е)\b"),
    re.compile(r"(?i)\bв\s*лс\b"),
    re.compile(r"(?i)\bв\s*личку\b"),
    re.compile(r"(?i)\bз(а)?п(и)?ш(и|ите)\s*в\s*лс\b"),
]


_SCAM_18PLUS_PATTERNS = [
    re.compile(r"(?i)\b(18\+|17\+)\b"),
    re.compile(r"(?i)\b18\s*г\.\b"),  # noaniq, lekin ba'zan "От 18+" kabi bo'ladi
    re.compile(r"(?i)\bporn(o|о)?\b"),
    re.compile(r"(?i)\bnsfw\b"),
]


_SCAM_GAMBLING_PATTERNS = [
    re.compile(r"(?i)\bbaccarat\b"),
    re.compile(r"(?i)\bлотере(я|и)\b"),
    re.compile(r"(?i)\bвыиграл(и|/)?\b"),
    re.compile(r"(?i)\bвыигра(л|ла|ем)\b"),
    re.compile(r"(?i)\b250\s*k\b", re.IGNORECASE),
    re.compile(r"(?i)\bиграю\s*туг\b"),
]


_SCAM_DELIVERY_PATTERNS = [
    re.compile(r"(?i)\bкурьер(ы|а|ов|ов)?\b"),
    re.compile(r"(?i)\bдостав(ка|ить|ки)\b"),
    re.compile(r"(?i)\bпoиcк\b"),
    re.compile(r"(?i)\bпоис(к|кa|кi)\b"),
    re.compile(r"(?i)\bперевез(ти|ем|ем)\b"),
    re.compile(r"(?i)\bпереезд\b"),
]


def _extract_text_for_scam(msg: Message) -> str:
    # Tekst bo'lmasa caption ham bo'lishi mumkin.
    return (msg.text or msg.caption or "").strip()


def _extract_links_blob(text: str) -> str:
    # Skor uchun: oddiy regex bilan topib, barchasini bitta blob qilib qaytaramiz.
    urls = re.findall(r"(https?://\S+|www\.\S+)", text or "", flags=re.IGNORECASE)
    return " ".join(urls)


def _fingerprint(text: str, max_len: int = 120) -> str:
    t = (text or "").lower()
    # Url/linklarni olib tashlaymiz, raqamlar/bo'shliqlarni umumiylashtiramiz.
    t = re.sub(r"https?://\S+|www\.\S+", "", t)
    t = re.sub(r"\d+", "#", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = t[:max_len]
    return hashlib.sha1(t.encode("utf-8", errors="ignore"), usedforsecurity=False).hexdigest()


def scam_score_and_hits(text: str) -> tuple[float, list[str]]:
    hits: list[str] = []
    s = 0.0

    if not text:
        return 0.0, hits

    links_blob = _extract_links_blob(text)
    all_blob = text + " " + links_blob

    # bad_domain
    for p in _SCAM_BAD_DOMAIN_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["bad_domain"]
            hits.append("bad_domain")
            break

    # dm_ls
    for p in _SCAM_DM_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["dm_ls"]
            hits.append("dm_ls")
            break

    # 18plus / adult hint
    for p in _SCAM_18PLUS_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["18plus_hint"]
            hits.append("18plus_hint")
            break

    # gambling
    for p in _SCAM_GAMBLING_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["gambling"]
            hits.append("gambling")
            break

    # delivery
    for p in _SCAM_DELIVERY_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["delivery"]
            hits.append("delivery")
            break

    return s, hits
