"""Safe DOCX and text-layer PDF extractors with zip-bomb and scan protection."""
from __future__ import annotations

import datetime as dt
import io
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.files.storage import default_storage
from PIL import Image
from pypdf import PdfReader

from articles.storage import optimized_image

MAX_DOCX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
MAX_DOCX_ENTRIES = 500
MAX_DOCX_IMAGES = 10
MAX_IMAGE_PIXELS = 25_000_000
MAX_PDF_PAGES = 30
MIN_PDF_CHARS = 200
MIN_PDF_CHARS_PER_PAGE = 30


class ExtractionError(RuntimeError):
    """User-facing extraction error with clear instructions."""


@dataclass
class ExtractedDocument:
    title_guess: str
    text: str
    images: list[dict[str, str]]


def _save_extracted_image(raw_bytes: bytes, filename: str, index: int) -> dict[str, str] | None:
    if len(raw_bytes) > settings.MAX_IMAGE_UPLOAD:
        return None
    old_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.width * img.height > MAX_IMAGE_PIXELS:
                return None
        optimized = optimized_image(io.BytesIO(raw_bytes), filename)
    except Exception:
        return None
    finally:
        Image.MAX_IMAGE_PIXELS = old_max

    if optimized is None:
        return None
    rel_path = f"submissions/{dt.date.today():%Y/%m}/{optimized.name}"
    saved_path = default_storage.save(rel_path, optimized)
    url = f"{settings.MEDIA_URL.rstrip('/')}/{saved_path.lstrip('/')}"
    return {
        "placeholder": f"[[IMG_{index}]]",
        "url": url,
        "path": saved_path,
        "alt": f"Иллюстрация {index}",
    }


def _parse_docx_rels(archive: zipfile.ZipFile) -> dict[str, str]:
    rels_name = "word/_rels/document.xml.rels"
    if rels_name not in archive.namelist():
        return {}
    try:
        root = ET.fromstring(archive.read(rels_name))
    except ET.ParseError:
        return {}
    mapping: dict[str, str] = {}
    for rel in root:
        rid = rel.attrib.get("Id")
        target = rel.attrib.get("Target", "")
        if rid and target:
            normalized = target.lstrip("/")
            if not normalized.startswith("word/"):
                normalized = f"word/{normalized}"
            mapping[rid] = normalized
    return mapping


def _extract_paragraph_text_and_rids(elem: ET.Element) -> tuple[str, list[str]]:
    texts: list[str] = []
    rids: list[str] = []
    for node in elem.iter():
        tag = node.tag
        if tag.endswith("}t") and node.text:
            texts.append(node.text)
        elif tag.endswith("}tab"):
            texts.append(" ")
        elif tag.endswith("}br"):
            texts.append("\n")
        elif tag.endswith("}blip"):
            for attr_name, attr_val in node.attrib.items():
                if attr_name.endswith("}embed") and attr_val:
                    rids.append(attr_val)
    return "".join(texts).strip(), rids


def extract_docx(file_path: str | Path) -> ExtractedDocument:
    try:
        archive = zipfile.ZipFile(file_path, "r")
    except (zipfile.BadZipFile, OSError):
        raise ExtractionError(
            "Не удалось открыть файл DOCX. Убедитесь, что это документ Word (.docx), а не переименованный .doc."
        ) from None

    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_DOCX_ENTRIES:
            raise ExtractionError("Файл DOCX содержит слишком много внутренних объектов и отклонён ради безопасности.")
        total_uncompressed = sum(info.file_size for info in infos)
        if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise ExtractionError("Распакованный размер DOCX превышает 30 МБ. Уменьшите размер картинок и загрузите снова.")
        if "word/document.xml" not in archive.namelist():
            raise ExtractionError("Внутри DOCX не найден основной текст документа (word/document.xml).")

        rels = _parse_docx_rels(archive)
        try:
            root = ET.fromstring(archive.read("word/document.xml"))
        except ET.ParseError:
            raise ExtractionError("XML-структура файла DOCX повреждена. Пересохраните документ в Word.") from None

        body = None
        for child in root:
            if child.tag.endswith("}body"):
                body = child
                break
        if body is None:
            raise ExtractionError("В документе DOCX не найдено содержимое.")

        lines: list[str] = []
        images: list[dict[str, str]] = []
        seen_rids: dict[str, str] = {}
        title_guess = ""

        def handle_rids(rids: list[str]) -> None:
            for rid in rids:
                if rid in seen_rids:
                    lines.append(seen_rids[rid])
                    continue
                if len(images) >= MAX_DOCX_IMAGES:
                    continue
                target = rels.get(rid)
                if not target or target not in archive.namelist():
                    continue
                info = archive.getinfo(target)
                if info.file_size > settings.MAX_IMAGE_UPLOAD:
                    continue
                saved = _save_extracted_image(archive.read(target), Path(target).name, len(images) + 1)
                if saved is not None:
                    images.append(saved)
                    seen_rids[rid] = saved["placeholder"]
                    lines.append(saved["placeholder"])

        for block in body:
            if block.tag.endswith("}p"):
                text, rids = _extract_paragraph_text_and_rids(block)
                if text:
                    if not title_guess and 4 <= len(text) <= 220:
                        title_guess = text
                    lines.append(text)
                handle_rids(rids)
            elif block.tag.endswith("}tbl"):
                for row in block.iter():
                    if row.tag.endswith("}tr"):
                        cells = []
                        for cell in row:
                            if cell.tag.endswith("}tc"):
                                cell_text, cell_rids = _extract_paragraph_text_and_rids(cell)
                                if cell_text:
                                    cells.append(cell_text)
                                handle_rids(cell_rids)
                        if cells:
                            lines.append(" | ".join(cells))

    joined = "\n\n".join(line for line in lines if line.strip())
    if not joined.strip():
        raise ExtractionError("В файле DOCX не найден текст. Проверьте документ и попробуйте снова.")
    return ExtractedDocument(title_guess=title_guess[:280], text=joined, images=images)


def extract_pdf(file_path: str | Path) -> ExtractedDocument:
    try:
        reader = PdfReader(str(file_path))
    except Exception:
        raise ExtractionError(
            "Не удалось прочитать PDF-файл. Проверьте, что файл не повреждён, или загрузите документ в формате .docx."
        ) from None

    if reader.is_encrypted:
        raise ExtractionError("PDF защищён паролем. Снимите защиту или загрузите документ в формате .docx.")

    num_pages = len(reader.pages)
    if num_pages == 0:
        raise ExtractionError("PDF-файл пуст.")
    if num_pages > MAX_PDF_PAGES:
        raise ExtractionError(
            f"В PDF слишком много страниц ({num_pages}). Допускается до {MAX_PDF_PAGES} страниц."
        )

    pages_text: list[str] = []
    for page in reader.pages:
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
            text = ""
        if text:
            pages_text.append(text)

    combined = "\n\n".join(pages_text).strip()
    non_ws = sum(1 for ch in combined if not ch.isspace())
    if non_ws < MIN_PDF_CHARS or (num_pages >= 2 and non_ws / num_pages < MIN_PDF_CHARS_PER_PAGE):
        raise ExtractionError(
            "Этот PDF похож на скан или изображение без текстового слоя. "
            "Загрузите исходный документ в Word (.docx) или PDF с выделяемым текстом."
        )

    first_line = next((line.strip() for line in combined.splitlines() if len(line.strip()) >= 4), "")
    return ExtractedDocument(title_guess=first_line[:280], text=combined, images=[])


def extract_document(file_path: str | Path) -> ExtractedDocument:
    suffix = Path(file_path).suffix.lower()
    if suffix == ".docx":
        return extract_docx(file_path)
    if suffix == ".pdf":
        return extract_pdf(file_path)
    raise ExtractionError("Поддерживаются только файлы .docx и .pdf (или ручной ввод текста).")
