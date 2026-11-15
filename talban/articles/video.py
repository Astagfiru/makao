"""Ссылка на видео (YouTube, RuTube, VK Видео) → адрес встроенного плеера."""
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

YOUTUBE_HOSTS = frozenset({"youtube.com", "m.youtube.com", "youtu.be", "youtube-nocookie.com"})
RUTUBE_HOSTS = frozenset({"rutube.ru"})
VK_HOSTS = frozenset({"vk.com", "vk.ru", "vkvideo.ru", "m.vk.com"})
# \Z вместо $: знак $ пропустил бы перевод строки в конце идентификатора
YOUTUBE_ID = re.compile(r"\A[A-Za-z0-9_-]{11}\Z")
RUTUBE_ID = re.compile(r"\A/(?:video|play/embed)/([0-9a-f]{32})/?\Z")
VK_ID = re.compile(r"video(-?\d+)_(\d+)")


@dataclass(frozen=True)
class VideoEmbed:
    provider: str
    embed_url: str


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def youtube_id(url: str) -> str | None:
    """Код ролика YouTube (11 знаков) из ссылки любого вида или None."""
    if _host(url) not in YOUTUBE_HOSTS:
        return None
    parsed = urlparse(url)
    if _host(url) == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        candidate = parse_qs(parsed.query).get("v", [""])[0]
    else:
        parts = parsed.path.strip("/").split("/")
        candidate = parts[1] if len(parts) > 1 and parts[0] in {"embed", "shorts", "live"} else ""
    return candidate if YOUTUBE_ID.match(candidate) else None


def parse_video_url(url: str) -> VideoEmbed | None:
    """Возвращает адрес плеера или None, если ссылка не похожа на видео с поддерживаемого сервиса."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return None
    host = _host(url)
    if host in YOUTUBE_HOSTS:
        video_id = youtube_id(url)
        return VideoEmbed("YouTube", f"https://www.youtube-nocookie.com/embed/{video_id}?autoplay=1") if video_id else None
    if host in RUTUBE_HOSTS:
        match = RUTUBE_ID.match(parsed.path)
        return VideoEmbed("RuTube", f"https://rutube.ru/play/embed/{match.group(1)}") if match else None
    if host in VK_HOSTS:
        match = VK_ID.search(parsed.path) or VK_ID.search(parsed.query)
        if not match:
            return None
        return VideoEmbed("VK Видео", f"https://vk.com/video_ext.php?oid={match.group(1)}&id={match.group(2)}&hd=2")
    return None
