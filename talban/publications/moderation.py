"""Zero-token algorithmic moderation before calling DeepSeek or publishing."""
from __future__ import annotations

import re
from dataclasses import dataclass

MIN_ARTICLE_CHARS = 300
MAX_ARTICLE_CHARS = 60_000
MAX_URLS_ALLOWED = 5

# Common Russian & Sakha obscene/profanity stems (checked as whole words / word starts)
PROFANITY_PATTERNS = (
    re.compile(r"\b(?:ху[йяеёию]|пизд|еб[аиуоы]|ёб|бля[дт]?|сук[аи]|муда[кч]|гандон|шлюх|пидор|педик)\w*", re.I),
    re.compile(r"\b(?:абас|көтөх|сиэбэтэх|дьаабы)\w*", re.I),
)

SPAM_PATTERNS = (
    re.compile(r"\b(?:казино|слоты|ставк[аи]\s+на\s+спорт|букмекер|1xbet|melbet|pin-?up)\b", re.I),
    re.compile(r"\b(?:крипт[оа]\w*|бинарн\w+\s+опцион|заработок\s+без\s+вложений|займ\w*\s+онлайн|микрозайм)\b", re.I),
    re.compile(r"\b(?:порно|интим\s+услуг|эскорт|виагра|сиалис)\b", re.I),
)

URL_RE = re.compile(r"https?://|www\.", re.I)


@dataclass
class ModerationResult:
    status: str  # "ok" | "review" | "reject"
    flags: list[str]
    reason: str = ""


def run_algorithmic_moderation(title: str, text: str) -> ModerationResult:
    combined = f"{title}\n{text}".strip()
    plain = re.sub(r"\[\[IMG_\d+\]\]", "", combined)
    plain = re.sub(r"<[^>]+>", " ", plain)
    plain = re.sub(r"\s+", " ", plain).strip()

    flags: list[str] = []

    if len(plain) < MIN_ARTICLE_CHARS:
        return ModerationResult(
            status="reject",
            flags=["too_short"],
            reason=f"Текст слишком короткий ({len(plain)} зн.). Для публикации нужно не менее {MIN_ARTICLE_CHARS} знаков.",
        )

    if len(plain) > MAX_ARTICLE_CHARS:
        return ModerationResult(
            status="reject",
            flags=["too_long"],
            reason=f"Текст превышает допустимый объём ({MAX_ARTICLE_CHARS} знаков). Сократите материал и повторите загрузку.",
        )

    for pattern in PROFANITY_PATTERNS:
        if pattern.search(plain):
            return ModerationResult(
                status="reject",
                flags=["profanity"],
                reason="Обнаружена ненормативная или грубая лексика. Удалите недопустимые выражения и отправьте текст снова.",
            )

    for pattern in SPAM_PATTERNS:
        if pattern.search(plain):
            return ModerationResult(
                status="reject",
                flags=["spam"],
                reason="Материал содержит признаки рекламы или запрещённого коммерческого спама.",
            )

    urls = URL_RE.findall(plain)
    if len(urls) > MAX_URLS_ALLOWED:
        return ModerationResult(
            status="reject",
            flags=["too_many_links"],
            reason=f"В тексте слишком много внешних ссылок ({len(urls)}). Допускается не более {MAX_URLS_ALLOWED}.",
        )

    letters = [ch for ch in plain if ch.isalpha()]
    if len(letters) < 150:
        return ModerationResult(
            status="reject",
            flags=["low_letter_ratio"],
            reason="В тексте недостаточно связного буквенного содержания (слишком много цифр или символов).",
        )

    if re.search(r"(.)\1{14,}", plain):
        return ModerationResult(
            status="reject",
            flags=["gibberish"],
            reason="Обнаружены длинные повторяющиеся последовательности символов. Проверьте текст перед публикацией.",
        )

    return ModerationResult(status="ok", flags=flags, reason="")
