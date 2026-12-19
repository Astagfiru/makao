"""Economical single-call DeepSeek metadata + moderation client with lossless local HTML formatting."""
from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings

from core.html import clean_html

logger = logging.getLogger(__name__)


class DeepSeekTransientError(RuntimeError):
    """Temporary API/network error that should be retried by the background worker."""


@dataclass
class DeepSeekResult:
    title: str
    lead: str
    html: str
    moderation_status: str  # "ok" | "review" | "reject"
    moderation_reason: str
    tokens_used: int = 0


SYSTEM_PROMPT = (
    "You are an editor and moderator for the family educational portal Talban (Russian and Sakha languages). "
    "Respond ONLY with valid JSON matching this exact schema:\n"
    '{"title":"concise article title in the original language","lead":"1-2 sentence summary (max 300 chars) in the original language",'
    '"mod":"ok|review|reject","reason":"short Russian explanation if review or reject, else empty string"}\n'
    "Rules:\n"
    "1. Preserve the author's original language (Russian or Sakha).\n"
    "2. Moderation: 'ok' for normal educational, methodological, cultural, or literary articles; "
    "'review' only if genuinely borderline; 'reject' only for hate speech, extremism, adult/illegal content, spam, or gibberish.\n"
    "3. Output ONLY compact JSON, no markdown."
)

EXCERPT_HEAD = 4000
EXCERPT_MID = 1500
EXCERPT_TAIL = 1500
EXCERPT_TOTAL = EXCERPT_HEAD + EXCERPT_MID + EXCERPT_TAIL


def _normalize_text(raw_text: str) -> str:
    cleaned = re.sub(r"[ \t]+", " ", raw_text or "")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def _build_moderation_excerpt(raw_text: str) -> str:
    """Keep DeepSeek input compact (~7k chars max) regardless of full article length."""
    text = re.sub(r"\[\[IMG_\d+\]\]", "", _normalize_text(raw_text)).strip()
    if len(text) <= EXCERPT_TOTAL:
        return text
    mid_start = max(EXCERPT_HEAD, (len(text) - EXCERPT_MID) // 2)
    return (
        text[:EXCERPT_HEAD].rstrip()
        + "\n...\n"
        + text[mid_start : mid_start + EXCERPT_MID].strip()
        + "\n...\n"
        + text[-EXCERPT_TAIL:].lstrip()
    )


def _render_blocks_to_html(blocks: list[dict], placeholders: list[str], images: list[dict[str, str]]) -> str:
    img_map = {img["placeholder"]: img for img in images if "placeholder" in img and "url" in img}
    parts: list[str] = []
    seen_placeholders: set[str] = set()

    for block in blocks:
        if not isinstance(block, dict):
            continue
        btype = str(block.get("t", "p")).lower()
        content = block.get("c", "")
        if btype == "img":
            token = str(content).strip()
            if token in img_map and token not in seen_placeholders:
                seen_placeholders.add(token)
                info = img_map[token]
                parts.append(
                    f'<figure class="image"><img src="{html.escape(info["url"])}" alt="{html.escape(info.get("alt", ""))}"></figure>'
                )
            continue
        if btype in {"ul", "ol"} and isinstance(content, list):
            items = "".join(f"<li>{html.escape(str(item).strip())}</li>" for item in content if str(item).strip())
            if items:
                parts.append(f"<{btype}>{items}</{btype}>")
            continue

        text = str(content).strip()
        if not text:
            continue
        for ph in placeholders:
            if ph in text:
                seen_placeholders.add(ph)
                info = img_map.get(ph)
                img_html = (
                    f'<figure class="image"><img src="{html.escape(info["url"])}" alt="{html.escape(info.get("alt", ""))}"></figure>'
                    if info
                    else ""
                )
                text = text.replace(ph, "")
                if img_html:
                    parts.append(img_html)
        if not text.strip():
            continue
        escaped = html.escape(text.strip())
        if btype == "h2":
            parts.append(f"<h2>{escaped}</h2>")
        elif btype == "h3":
            parts.append(f"<h3>{escaped}</h3>")
        elif btype == "quote":
            parts.append(f"<blockquote><p>{escaped}</p></blockquote>")
        else:
            parts.append(f"<p>{escaped}</p>")

    # Guarantee every extracted image placeholder is present in the output
    for ph in placeholders:
        if ph not in seen_placeholders and ph in img_map:
            info = img_map[ph]
            parts.append(
                f'<figure class="image"><img src="{html.escape(info["url"])}" alt="{html.escape(info.get("alt", ""))}"></figure>'
            )

    return clean_html("\n".join(parts))


def local_fallback_format(
    *,
    raw_text: str,
    title_hint: str,
    placeholders: list[str],
    images: list[dict[str, str]],
    moderation_status: str = "ok",
    moderation_reason: str = "",
) -> DeepSeekResult:
    """Lossless deterministic HTML formatter preserving every paragraph and extracted image."""
    normalized = _normalize_text(raw_text)
    paragraphs = [p.strip() for p in normalized.split("\n\n") if p.strip()]
    title = title_hint.strip() or (paragraphs[0][:200] if paragraphs else "Без названия")
    blocks: list[dict] = []
    for idx, para in enumerate(paragraphs):
        if para in placeholders:
            blocks.append({"t": "img", "c": para})
        elif idx == 0 and para.strip() == title.strip():
            continue  # avoid repeating the exact article H1 as the first body paragraph
        else:
            blocks.append({"t": "p", "c": para})
    if not blocks and paragraphs:
        blocks = [{"t": "p", "c": p} for p in paragraphs]
    rendered = _render_blocks_to_html(blocks, placeholders, images)
    lead = next((p for p in paragraphs if p not in placeholders and p != title), "")[:350]
    return DeepSeekResult(
        title=title[:280],
        lead=lead,
        html=rendered,
        moderation_status=moderation_status,
        moderation_reason=moderation_reason,
        tokens_used=0,
    )


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _active_providers() -> list[dict]:
    if getattr(settings, "DEEPSEEK_API_KEY", ""):
        return [
            {
                "name": "deepseek",
                "url": settings.DEEPSEEK_API_URL,
                "key": settings.DEEPSEEK_API_KEY,
                "model": settings.DEEPSEEK_MODEL,
            }
        ] + list(getattr(settings, "AI_PROVIDERS", []))
    providers = list(getattr(settings, "DEEPSEEK_PROVIDERS", []))
    if providers:
        return providers
    return list(getattr(settings, "AI_PROVIDERS", []))


def structure_and_moderate(
    *,
    raw_text: str,
    title_hint: str,
    rubric_name: str,
    placeholders: list[str],
    images: list[dict[str, str]] | None = None,
) -> DeepSeekResult:
    images = images or []
    base = local_fallback_format(
        raw_text=raw_text,
        title_hint=title_hint,
        placeholders=placeholders,
        images=images,
    )
    providers = _active_providers()
    if not settings.DEEPSEEK_ENABLED or not providers:
        return base

    excerpt = _build_moderation_excerpt(raw_text)
    user_prompt = (
        f"Rubric: {rubric_name}\n"
        f"Title hint: {title_hint}\n"
        f"Excerpt:\n{excerpt}"
    )

    last_transient = False
    parsed = None
    tokens_used = 0

    for provider in providers:
        payload = {
            "model": provider["model"],
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "temperature": 0.1,
            "max_tokens": 500,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            provider["url"],
            data=body,
            headers={
                "Authorization": f"Bearer {provider['key']}",
                "Content-Type": "application/json; charset=utf-8",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=settings.DEEPSEEK_TIMEOUT) as response:
                raw_resp = response.read(512 * 1024)
        except HTTPError as exc:
            logger.warning("DeepSeek provider %s returned HTTP %s", provider.get("name"), exc.code)
            if exc.code in {429, 500, 502, 503, 504}:
                last_transient = True
            continue
        except (URLError, TimeoutError, OSError):
            logger.warning("DeepSeek provider %s network timeout", provider.get("name"))
            last_transient = True
            continue

        try:
            data = json.loads(raw_resp.decode("utf-8"))
            content = _strip_json_fences(data["choices"][0]["message"]["content"])
            usage = data.get("usage") or {}
            tokens_used = int(usage.get("total_tokens") or 0)
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                break
            parsed = None
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
            logger.warning("DeepSeek provider %s returned invalid JSON", provider.get("name"))
            last_transient = True
            continue

    if parsed is None:
        if last_transient:
            raise DeepSeekTransientError("All DeepSeek providers failed temporarily")
        return local_fallback_format(
            raw_text=raw_text,
            title_hint=title_hint,
            placeholders=placeholders,
            images=images,
            moderation_status="review",
            moderation_reason="Материал передан на проверку редактору.",
        )

    mod = str(parsed.get("mod", "review")).lower()
    if mod not in {"ok", "review", "reject"}:
        mod = "review"
    reason = str(parsed.get("reason", "")).strip()[:500]
    title = clean_html(str(parsed.get("title") or base.title or "Без названия"))
    title = re.sub(r"<[^>]+>", "", title).strip()[:280] or base.title
    lead = clean_html(str(parsed.get("lead") or base.lead or ""))
    lead = re.sub(r"<[^>]+>", "", lead).strip()[:380]

    # If the provider returned optional blocks (e.g. in tests), render & sanitize them; otherwise keep lossless full body.
    blocks = parsed.get("blocks")
    body_html = _render_blocks_to_html(blocks, placeholders, images) if isinstance(blocks, list) and blocks else base.html

    return DeepSeekResult(
        title=title,
        lead=lead,
        html=body_html,
        moderation_status=mod,
        moderation_reason=reason,
        tokens_used=tokens_used,
    )
