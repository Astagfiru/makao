"""Последние видео YouTube-каналов для боковой колонки.

RSS-лент у YouTube больше нет, поэтому список роликов берётся со страницы «Видео» канала —
из данных ytInitialData, которые страница содержит для браузера. Команда fetch_channels обновляет
список по расписанию и скачивает превью к нам; сайт только читает готовый файл media/channels/latest.json.
"""
import json
import logging
import re
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache

from articles.images import IMAGE_ERRORS, to_webp, write_atomically

logger = logging.getLogger(__name__)

CHANNELS_DIR = "channels"
DATA_FILE = "latest.json"
CACHE_KEY = "youtube-channels"
CACHE_SECONDS = 300
TIMEOUT_SECONDS = 20
THUMB_WIDTH = 320
TITLE_LENGTH = 120
VIDEO_ID = re.compile(r"\A[A-Za-z0-9_-]{11}\Z")
INITIAL_DATA = re.compile(r"var ytInitialData = (\{.*?\});</script>", re.S)
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
VIDEO_LOCKUP = "LOCKUP_CONTENT_TYPE_VIDEO"


def channel_url(handle: str) -> str:
    return f"https://www.youtube.com/@{handle}"


def _channels_dir() -> Path:
    return Path(settings.MEDIA_ROOT) / CHANNELS_DIR


def _read_saved() -> list[dict]:
    try:
        saved = json.loads((_channels_dir() / DATA_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in saved if isinstance(item, dict)] if isinstance(saved, list) else []


def _build() -> list[dict]:
    """Каналы из настроек (их порядок и адреса главнее) + сохранённые названия и видео."""
    saved = {item.get("handle"): item for item in _read_saved()}
    channels = []
    for config in settings.YOUTUBE_CHANNELS:
        stored = saved.get(config["handle"], {})
        videos = [
            {"id": video["id"], "title": video.get("title", ""),
             "url": f"https://www.youtube.com/watch?v={video['id']}",
             "thumb_url": f"{settings.MEDIA_URL}{CHANNELS_DIR}/{video['id']}.webp"}
            for video in stored.get("videos", [])
            if isinstance(video, dict) and VIDEO_ID.match(str(video.get("id", "")))
        ]
        channels.append({"handle": config["handle"], "title": stored.get("title") or config["title"],
                         "url": channel_url(config["handle"]), "videos": videos})
    return channels


def load_channels() -> list[dict]:
    """Время изменения файла входит в ключ кэша: свежий список виден всем процессам сайта сразу."""
    try:
        version = (_channels_dir() / DATA_FILE).stat().st_mtime_ns
    except OSError:
        version = 0
    return cache.get_or_set(f"{CACHE_KEY}:{version}", _build, CACHE_SECONDS)


def _download(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "ru-RU,ru;q=0.9"})
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # адреса только youtube.com и ytimg.com
        return response.read()


def _walk(node: object):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _video_from(node: dict) -> dict | None:
    if "lockupViewModel" in node:
        lockup = node["lockupViewModel"]
        if lockup.get("contentType", VIDEO_LOCKUP) != VIDEO_LOCKUP:
            return None
        video_id = str(lockup.get("contentId", ""))
        title = lockup.get("metadata", {}).get("lockupMetadataViewModel", {}).get("title", {}).get("content", "")
    elif "videoRenderer" in node:
        renderer = node["videoRenderer"]
        video_id = str(renderer.get("videoId", ""))
        title = (renderer.get("title", {}).get("runs") or [{}])[0].get("text", "")
    else:
        return None
    if not VIDEO_ID.match(video_id) or not title:
        return None
    return {"id": video_id, "title": title.strip()[:TITLE_LENGTH]}


def parse_channel_page(html: str) -> tuple[str, list[dict]]:
    """Название канала и его ролики, новые первыми."""
    match = INITIAL_DATA.search(html)
    if not match:
        raise ValueError("на странице канала нет списка видео")
    data = json.loads(match.group(1))
    title = data.get("metadata", {}).get("channelMetadataRenderer", {}).get("title", "")
    videos, seen = [], set()
    for node in _walk(data):
        video = _video_from(node)
        if video and video["id"] not in seen:
            seen.add(video["id"])
            videos.append(video)
    return str(title)[:TITLE_LENGTH], videos


def _save_thumbnail(video_id: str) -> None:
    target = _channels_dir() / f"{video_id}.webp"
    if target.exists():
        return
    data = _download(f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg")
    webp, _size = to_webp(BytesIO(data), max_side=THUMB_WIDTH)
    write_atomically(target, webp)


def _fetch_one(config: dict) -> dict:
    page = _download(f"{channel_url(config['handle'])}/videos").decode("utf-8", "replace")
    title, videos = parse_channel_page(page)
    kept = []
    for video in videos:
        if len(kept) >= settings.CHANNEL_VIDEOS:
            break
        try:
            _save_thumbnail(video["id"])
        except IMAGE_ERRORS as error:
            logger.warning("Превью %s не скачалось: %s", video["id"], error)
            continue
        kept.append(video)
    if not kept:
        raise ValueError("не удалось получить ни одного видео")
    return {"handle": config["handle"], "title": title or config["title"], "videos": kept}


def fetch_channels() -> list[str]:
    """Обновляет список видео всех каналов. Если канал не ответил, остаётся его прежний список."""
    previous = {item.get("handle"): item for item in _read_saved()}
    result, report = [], []
    for config in settings.YOUTUBE_CHANNELS:
        try:
            channel = _fetch_one(config)
            report.append(f"{config['handle']}: {len(channel['videos'])} видео")
        except (OSError, ValueError, KeyError) as error:
            logger.warning("Канал %s не обновился: %s", config["handle"], error)
            channel = previous.get(config["handle"])
            report.append(f"{config['handle']}: ошибка ({error}), оставлен прежний список")
        if channel:
            result.append(channel)
    folder = _channels_dir()
    write_atomically(folder / DATA_FILE, json.dumps(result, ensure_ascii=False, indent=1).encode("utf-8"))
    used = {f"{video['id']}.webp" for channel in result for video in channel["videos"]}
    for old in folder.glob("*.webp"):
        if old.name not in used:
            old.unlink(missing_ok=True)
    cache.delete(CACHE_KEY)
    return report
