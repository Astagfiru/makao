"""Генерация наградных документов на базе contests/documents.py, предпросмотр DOCX и отправка на e-mail."""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone

from .documents import DOCUMENT_TYPES, build_award_filename, render_award_jpeg

DOC_TITLES = {
    "diploma": "Диплом",
    "certificate": "Сертификат",
    "thanks": "Благодарственное письмо руководителю",
}


def parse_supervisors(raw: str) -> list[str]:
    """Разбирает строку руководителей (через ';', перевод строки или ',' между ФИО) в список."""
    if not raw or not raw.strip():
        return []
    chunks = re.split(r"[;\n]+", raw.strip())
    result: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        part = chunk.strip()
        if not part:
            continue
        # Если в одной строке перечислены несколько ФИО через запятую (напр. «Иванова А. А., Петрова Б. Б.»),
        # делим по запятой только если часть после запятой похожа на ФИО (с заглавной буквы и >= 2 слов),
        # чтобы не разрывать «Сидорова Анна Николаевна, учитель».
        subparts = [p.strip() for p in part.split(",") if p.strip()]
        if len(subparts) > 1:
            merged: list[str] = [subparts[0]]
            for nxt in subparts[1:]:
                words = nxt.split()
                looks_like_fio = len(words) >= 2 and words[0][:1].isupper()
                if looks_like_fio:
                    merged.append(nxt)
                else:
                    merged[-1] = f"{merged[-1]}, {nxt}"
        else:
            merged = subparts
        for item in merged:
            key = item.lower()
            if item and key not in seen:
                seen.add(key)
                result.append(item)
    return result


def default_recipient_name(
    application,
    doc_kind: str = "diploma",
    supervisor_index: int | None = None,
) -> str:
    if doc_kind == "thanks":
        supervisors = parse_supervisors(application.supervisor_name)
        if supervisors:
            idx = 0 if supervisor_index is None else max(0, min(supervisor_index, len(supervisors) - 1))
            return supervisors[idx]
        return (application.participant_full_name or "").strip() or application.applicant_full_name.strip()
    return (application.participant_full_name or "").strip() or application.applicant_full_name.strip()


def build_award_values(
    application,
    *,
    doc_kind: str = "diploma",
    supervisor_index: int | None = None,
    recipient_name: str = "",
    recipient_age: str = "",
    result_text: str = "",
    institution: str = "",
    leaders: str = "",
    work: str = "",
    location_year: str = "",
) -> dict[str, str]:
    """Собирает словарь полей для contests.documents.render_award_jpeg."""
    kind = doc_kind if doc_kind in DOCUMENT_TYPES else "diploma"
    recipient = (recipient_name or default_recipient_name(application, kind, supervisor_index=supervisor_index)).strip()

    inst = (institution or "").strip()
    if not inst:
        parts = [p.strip() for p in (application.study_or_work_place, application.locality) if p and p.strip()]
        inst = ", ".join(parts)

    if kind == "thanks":
        age = ""
        participant = (application.participant_full_name or application.applicant_full_name).strip()
        p_age = (application.participant_age_or_birth or "").strip()
        participant_full = f"{participant}, {p_age}" if p_age else participant
        leaders_label = "Участник: "
        leaders_val = (leaders if leaders != "" else participant_full).strip()
        work_label = "Работа: "
        work_val = (work or (f"«{application.work_title}»" if application.work_title else "")).strip()
    else:
        age = (recipient_age or application.participant_age_or_birth or "").strip()
        supervisors = parse_supervisors(application.supervisor_name)
        leaders_val = (leaders if leaders != "" else ", ".join(supervisors)).strip()
        leaders_label = "Руководители: " if (len(supervisors) > 1 or "," in leaders_val or ";" in leaders_val) else "Руководитель: "
        work_label = "Работа: "
        work_val = (work or (f"«{application.work_title}»" if application.work_title else "")).strip()

    year = timezone.localdate().year
    loc_year = (location_year or f"Якутск, {year} г.").strip()
    result = (result_text if result_text != "" else (application.evaluation_result or "")).strip()

    return {
        "document_type": kind,
        "recipient_name": recipient,
        "recipient_age": age,
        "award_result": result,
        "institution": inst,
        "leaders_label": leaders_label,
        "leaders": leaders_val,
        "work_label": work_label,
        "work": work_val,
        "contest_line_1": "в республиканском конкурсе",
        "contest_line_2": f"«{application.contest.title_ru}»,",
        "contest_line_3": "посвящённого Году культуры в Якутии",
        "editor_label": "Главный редактор:",
        "editor_name": "А.А. Кузьмина",
        "location_year": loc_year,
    }


def render_award_jpg(
    application,
    *,
    doc_kind: str = "diploma",
    supervisor_index: int | None = None,
    recipient_name: str = "",
    recipient_age: str = "",
    result_text: str = "",
    institution: str = "",
    leaders: str = "",
    work: str = "",
    location_year: str = "",
) -> tuple[bytes, str]:
    """Возвращает (байты JPG, имя файла) на базе фирменного шаблона award_base.jpg."""
    values = build_award_values(
        application,
        doc_kind=doc_kind,
        supervisor_index=supervisor_index,
        recipient_name=recipient_name,
        recipient_age=recipient_age,
        result_text=result_text,
        institution=institution,
        leaders=leaders,
        work=work,
        location_year=location_year,
    )
    jpg_bytes = render_award_jpeg(values)
    try:
        filename = build_award_filename(values)
    except ValueError:
        filename = f"{values['document_type']}_{application.public_number}.jpg"
    return jpg_bytes, filename


def extract_docx_preview(file_obj, max_chars: int = 8000) -> str:
    """Извлекает текст абзацев из .docx без сторонних зависимостей для быстрого чтения в админке."""
    raw = file_obj.read()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if "word/document.xml" not in archive.namelist():
            return ""
        xml_bytes = archive.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    total = 0
    for elem in root.iter():
        if elem.tag.endswith("}p"):
            texts = [t.text for t in elem.iter() if t.tag.endswith("}t") and t.text]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
                total += len(line) + 1
                if total >= max_chars:
                    paragraphs.append("… (показан фрагмент документа)")
                    break
    return "\n\n".join(paragraphs)


def send_award_email(
    application,
    jpg_bytes: bytes,
    *,
    filename: str = "",
    doc_kind: str = "diploma",
    supervisor_index: int | None = None,
    recipient_name: str = "",
    result_text: str = "",
    extra_attachments: list[tuple[bytes, str]] | None = None,
) -> None:
    """Отправляет готовый JPG наградного документа (или комплект) на e-mail заявителя."""
    if application.payment_status != application.STATUS_PAID:
        raise RuntimeError("Наградные документы можно отправлять только после успешной оплаты.")
    if not settings.EMAIL_ENABLED:
        raise RuntimeError("SMTP-почта не настроена в .env.")
    if not application.applicant_email:
        raise RuntimeError("У заявки не указан адрес электронной почты.")

    kind = doc_kind if doc_kind in DOC_TITLES else "diploma"
    title = DOC_TITLES[kind]
    recipient = (recipient_name or default_recipient_name(application, kind, supervisor_index=supervisor_index)).strip()
    result = (result_text or application.evaluation_result or "").strip()

    subject = f"{title} конкурса «{application.contest.title_ru}» — заявка {application.public_number}"
    lines = [
        "Здравствуйте!",
        "",
        f"Направляем вам наградной документ ({title.lower()}) по итогам конкурса «{application.contest.title_ru}».",
        f"Получатель: {recipient}",
    ]
    if result and kind == "diploma":
        lines.append(f"Результат: {result}")
    if application.nomination:
        lines.append(f"Номинация: {application.nomination.name_ru}")
    if application.work_title:
        lines.append(f"Работа: {application.work_title}")
    lines.extend([
        "",
        "Документ прикреплён к письму в формате JPG.",
        "С уважением, образовательный портал «Талбан» (https://talban.ru/)",
    ])

    attach_name = filename or f"{kind}_{application.public_number}.jpg"
    message = EmailMessage(
        subject=subject,
        body="\n".join(lines),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[application.applicant_email],
    )
    message.attach(attach_name, jpg_bytes, "image/jpeg")
    for extra_bytes, extra_name in (extra_attachments or ()):
        message.attach(extra_name, extra_bytes, "image/jpeg")
    message.send(fail_silently=False)

    application.award_sent_at = timezone.now()
    update_fields = ["award_sent_at"]
    if not application.award_package_status and not application.award_package_sent_at:
        application.award_package_status = "manual"
        update_fields.append("award_package_status")
    application.save(update_fields=update_fields)


def send_award_package_email(application, *, correction_notice: str = "") -> None:
    """Send the certificate, diploma, and supervisor thanks letter as one email."""
    if application.payment_status != application.STATUS_PAID:
        raise RuntimeError("Наградные документы можно отправлять только после успешной оплаты.")
    if not settings.EMAIL_ENABLED:
        raise RuntimeError("SMTP-почта не настроена в .env.")
    if not application.applicant_email:
        raise RuntimeError("У заявки не указан адрес электронной почты.")

    attachments: list[tuple[bytes, str]] = []
    for kind in ("certificate", "diploma"):
        image, filename = render_award_jpg(application, doc_kind=kind)
        attachments.append((image, filename))

    supervisors = parse_supervisors(application.supervisor_name)
    supervisor_indexes = range(len(supervisors)) if supervisors else (None,)
    for index in supervisor_indexes:
        image, filename = render_award_jpg(application, doc_kind="thanks", supervisor_index=index)
        attachments.append((image, filename))

    participant = (application.participant_full_name or application.applicant_full_name).strip()
    subject_title = "Исправленные наградные документы" if correction_notice else "Наградные документы"
    subject = f"{subject_title} конкурса — заявка {application.public_number}"
    lines = [
        "Здравствуйте!",
        "",
    ]
    if correction_notice:
        lines.extend([correction_notice, ""])
    lines.extend([
        f"Поздравляем с результатом «{application.evaluation_result}» в конкурсе «{application.contest.title_ru}».",
        f"Участник: {participant}.",
    ])
    if application.nomination:
        lines.append(f"Номинация: {application.nomination.name_ru}.")
    if application.work_title:
        lines.append(f"Работа: {application.work_title}.")
    lines.extend([
        "",
        "К письму приложены сертификат, диплом и благодарственное письмо.",
        "С уважением, образовательный портал «Талбан» (https://talban.ru/)",
    ])

    message = EmailMessage(
        subject=subject,
        body="\n".join(lines),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[application.applicant_email],
    )
    for image, filename in attachments:
        message.attach(filename, image, "image/jpeg")
    message.send(fail_silently=False)

    sent_at = timezone.now()
    application.award_sent_at = sent_at
    application.award_package_sent_at = sent_at
    application.save(update_fields=["award_sent_at", "award_package_sent_at"])
