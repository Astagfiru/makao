"""Перенос статей со старого сайта (WordPress) из папки export_for_migration.

Что происходит с каждой записью:
  * фото уменьшаются и переводятся в WebP, аудио/видео/документы копируются как есть;
  * у всех файлов имена становятся латинскими (talban.ru/media/wp/2020/11/foto-1a2b3c4d.webp);
  * записи рубрики «Видео», где заголовком была ссылка на YouTube, получают нормальный заголовок и плеер;
  * картинки с чужих сайтов, которые не удалось скачать, убираются.
Импорт можно запускать повторно: записи узнаются по номеру со старого сайта. Уже перенесённые
пропускаются (их мог поправить редактор); перезаписать их можно только явно, с флагом --update.
"""
import datetime as dt
import hashlib
import json
import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from PIL import Image

from core.text import plain_text, shorten, translit_slug

from .images import IMAGE_ERRORS, to_webp
from .models import Article, Rubric
from .rubrics_seed import ensure_rubrics
from .video import parse_video_url

logger = logging.getLogger(__name__)

IMPORT_DIR = "wp"
POSTS_FILE = "posts.json"
IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"})
# Что можно скопировать как есть. Всё остальное (.html, .svg, .js…) браузер мог бы выполнить как страницу сайта.
COPIED_SUFFIXES = frozenset({".mp3", ".m4a", ".ogg", ".wav", ".mp4", ".webm", ".pdf", ".doc", ".docx"})
OLD_SITE_LINK = re.compile(r"href=\"https?://(?:www\.)?sakhaetigentyla\.ru/?\"")
LOCAL_REFERENCE = re.compile(r"(src|href)=\"(media/[^\"]+)\"")
IMAGE_TAG = re.compile(r"<img\b[^>]*>")
BARE_VIDEO_LINK = re.compile(r"<figure>\s*<div>\s*(https?://[^\s<]+)\s*</div>\s*</figure>")
VIDEO_AS_IMAGE = re.compile(r"<img\b[^>]*\ssrc=\"([^\"]+\.(?:mp4|webm))\"[^>]*>")
# Картинка с подписью в том виде, в каком её понимает редактор админки
IMAGE_FIGURE = re.compile(r"<figure>(?=\s*<img\b)")
IMAGE_FIGURE_OPEN = '<figure class="image">'
SIZE_ATTRIBUTES = re.compile(r"\s(?:width|height)=\"[^\"]*\"")
MAX_TITLE = 300
FALLBACK_TITLE_LENGTH = 90


@dataclass(frozen=True)
class ImportedFile:
    url: str
    name: str  # путь внутри MEDIA_ROOT
    size: tuple[int, int] | None = None  # ширина и высота, только для картинок


@dataclass
class ImportReport:
    created: int = 0
    updated: int = 0
    kept: int = 0
    files_copied: int = 0
    files_reused: int = 0
    missing_files: list[str] = field(default_factory=list)
    bad_images: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"Материалов создано: {self.created}, обновлено: {self.updated}, "
                f"оставлено без изменений: {self.kept}. "
                f"Файлов перенесено: {self.files_copied}, уже было на месте: {self.files_reused}. "
                f"Не найдено файлов: {len(self.missing_files)}, испорченных картинок: {len(self.bad_images)}, "
                f"пропущено по типу: {len(self.skipped_files)}.")


class MediaImporter:
    """Переносит файлы из выгрузки в MEDIA_ROOT/wp и помнит, что уже перенесено."""

    def __init__(self, export_dir: Path, report: ImportReport) -> None:
        self.export_dir = export_dir
        self.media_root = Path(settings.MEDIA_ROOT)
        self.report = report
        self._done: dict[str, ImportedFile | None] = {}

    def import_file(self, source_rel: str) -> ImportedFile | None:
        if source_rel not in self._done:
            self._done[source_rel] = self._import(source_rel)
        return self._done[source_rel]

    def _import(self, source_rel: str) -> ImportedFile | None:
        source = (self.export_dir / source_rel).resolve()
        if not source.is_relative_to(self.export_dir.resolve()) or not source.is_file():
            self.report.missing_files.append(source_rel)
            return None
        suffix = source.suffix.lower()
        if suffix in IMAGE_SUFFIXES:
            return self._import_image(source, source_rel)
        if suffix not in COPIED_SUFFIXES:
            logger.warning("Файл %s пропущен: такой тип на сайт не переносится", source_rel)
            self.report.skipped_files.append(source_rel)
            return None
        return self._copy(source, source_rel, suffix)

    def _target_name(self, source_rel: str, suffix: str) -> str:
        """media/2020/11/Фото к статье.jpg → wp/2020/11/foto-k-state-1a2b3c4d.webp (всегда одно и то же)."""
        parts = Path(source_rel).parts[1:]  # без ведущего «media»
        folders = [translit_slug(part, 40) for part in parts[:-1]]
        digest = hashlib.sha1(source_rel.encode("utf-8")).hexdigest()[:8]
        filename = f"{translit_slug(Path(parts[-1]).stem, 50)}-{digest}{suffix}"
        return "/".join([IMPORT_DIR, *folders, filename])

    def _import_image(self, source: Path, source_rel: str) -> ImportedFile | None:
        name = self._target_name(source_rel, ".webp")
        target = self.media_root / name
        try:
            if target.exists():
                with Image.open(target) as existing:
                    size = existing.size
                self.report.files_reused += 1
            else:
                data, size = to_webp(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                self.report.files_copied += 1
        except IMAGE_ERRORS as error:
            logger.warning("Картинка %s не читается: %s", source_rel, error)
            self.report.bad_images.append(source_rel)
            return None
        return ImportedFile(f"{settings.MEDIA_URL}{name}", name, size)

    def _copy(self, source: Path, source_rel: str, suffix: str) -> ImportedFile:
        name = self._target_name(source_rel, suffix)
        target = self.media_root / name
        if target.exists() and target.stat().st_size == source.stat().st_size:
            self.report.files_reused += 1
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            self.report.files_copied += 1
        return ImportedFile(f"{settings.MEDIA_URL}{name}", name)


@dataclass(frozen=True)
class PreparedPost:
    title: str
    body: str
    video_url: str


def split_video_post(title: str, content_html: str) -> PreparedPost:
    """Запись «Видео»: заголовком была ссылка, а настоящим названием — текст записи."""
    real_title = plain_text(content_html)
    return PreparedPost(title=shorten(real_title, MAX_TITLE) or title, body="", video_url=title.strip())


def extract_body_videos(body: str, video_url: str) -> tuple[str, str]:
    """Первая ссылка на ролик в тексте становится плеером статьи, остальные — обычными ссылками."""
    def replace(match: re.Match[str]) -> str:
        nonlocal video_url
        url = match.group(1)
        if not video_url and parse_video_url(url):
            video_url = url
            return ""
        return f'<p><a href="{url}">{url}</a></p>'

    return BARE_VIDEO_LINK.sub(replace, body), video_url


def wrap_leading_text(body: str) -> str:
    """Текст до первого тега (в одной старой записи) оборачивает в абзац."""
    if not body or body.lstrip().startswith("<"):
        return body
    head, tag, tail = body.partition("<")
    return f"<p>{head.strip()}</p>\n{tag}{tail}"


class PostImporter:
    """Переносит записи. Уже перенесённые не трогает — их мог поправить редактор.

    update_existing=True перезаписывает и их (заголовок, текст, обложку); статус «опубликовано» при этом не меняется.
    """

    def __init__(self, export_dir: Path, update_existing: bool = False) -> None:
        self.export_dir = export_dir
        self.update_existing = update_existing
        self.report = ImportReport()
        self.media = MediaImporter(export_dir, self.report)
        self.rubrics: dict[int, Rubric] = {}

    def run(self, limit: int | None = None) -> ImportReport:
        posts = json.loads((self.export_dir / POSTS_FILE).read_text(encoding="utf-8"))
        self.rubrics = ensure_rubrics()
        for post in posts[:limit]:
            with transaction.atomic():
                self._import_post(post)
        return self.report

    def _import_post(self, post: dict) -> None:
        article = Article.objects.filter(legacy_id=post["id"]).first()
        is_new = article is None
        if not is_new and not self.update_existing:
            self.report.kept += 1
            return
        prepared = self._prepare(post)
        cover = self.media.import_file(post["featured_image"]["path"]) if post["featured_image"] else None
        article = article or Article(legacy_id=post["id"], is_published=True)
        article.title = prepared.title
        article.body = prepared.body
        article.video_url = prepared.video_url
        article.lead = plain_text(post.get("excerpt") or "")[:400]
        article.published_at = timezone.make_aware(dt.datetime.fromisoformat(post["date"]))
        if cover and cover.size:
            article.cover.name = cover.name
            article.cover_width, article.cover_height = cover.size
            article.cover_alt = _human_alt(post["featured_image"].get("alt", ""))
        article.save()
        article.rubrics.set(self._rubrics_for(post))
        if is_new:
            self.report.created += 1
        else:
            self.report.updated += 1

    def _rubrics_for(self, post: dict) -> list[Rubric]:
        found = [self.rubrics[category["id"]] for category in post["categories"]
                 if category["id"] in self.rubrics]
        return found or [self.rubrics[1]]

    def _prepare(self, post: dict) -> PreparedPost:
        title, content = post["title"].strip(), post["content_html"]
        if title.startswith("http") and parse_video_url(title):
            return split_video_post(title, content)
        body, video_url = extract_body_videos(content, "")
        body = VIDEO_AS_IMAGE.sub(r'<video controls src="\1"></video>', body)
        body = OLD_SITE_LINK.sub('href="/"', body)
        body = self._rewrite_files(wrap_leading_text(body))
        body = IMAGE_FIGURE.sub(IMAGE_FIGURE_OPEN, body)
        return PreparedPost(title=title[:MAX_TITLE] or shorten(plain_text(body), FALLBACK_TITLE_LENGTH),
                            body=body, video_url=video_url)

    def _rewrite_files(self, body: str) -> str:
        """Подставляет новые адреса файлов; картинкам добавляет ширину и высоту, чтобы страница не прыгала."""
        def rewrite_image(match: re.Match[str]) -> str:
            tag = match.group(0)
            reference = LOCAL_REFERENCE.search(tag)
            if not reference:
                return tag
            imported = self.media.import_file(reference.group(2))
            if imported is None or imported.size is None:
                return ""
            width, height = imported.size
            bare = SIZE_ATTRIBUTES.sub("", tag).replace(reference.group(0), f'src="{imported.url}"')
            return bare.replace("<img", f'<img width="{width}" height="{height}"', 1)

        def rewrite_other(match: re.Match[str]) -> str:
            imported = self.media.import_file(match.group(2))
            return f'{match.group(1)}="{imported.url if imported else "#"}"'

        return LOCAL_REFERENCE.sub(rewrite_other, IMAGE_TAG.sub(rewrite_image, body))


def _human_alt(alt: str) -> str:
    """Подпись к обложке берём, только если это фраза, а не имя файла вроде «Без-имени-1»."""
    cleaned = alt.strip()
    looks_like_filename = " " not in cleaned or bool(re.search(r"без[ -]имени|фото[ -]к[ -]стать", cleaned, re.I))
    return "" if looks_like_filename else cleaned[:200]
