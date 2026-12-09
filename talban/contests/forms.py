import re
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

from core import i18n

from .models import Contest, ContestApplication, Nomination

ALLOWED_WORK_EXTENSIONS = frozenset({
    ".jpg", ".jpeg", ".png", ".pdf", ".doc", ".docx", ".mp4", ".mov", ".avi",
})
MAGIC_SIGNATURES = {
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".pdf": (b"%PDF-",),
    ".docx": (b"PK\x03\x04", b"PK\x05\x06"),
    ".doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
}


def _normalize_ru_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        digits = "7" + digits
    elif len(digits) == 11 and digits[0] == "8":
        digits = "7" + digits[1:]
    if len(digits) != 11 or digits[0] != "7":
        raise ValidationError("Укажите корректный российский номер телефона в формате +7 (XXX) XXX-XX-XX.")
    return f"+7 ({digits[1:4]}) {digits[4:7]}-{digits[7:9]}-{digits[9:11]}"


def _validate_work_file(uploaded) -> None:
    ext = Path(uploaded.name or "").suffix.lower()
    if ext not in ALLOWED_WORK_EXTENSIONS:
        raise ValidationError("Допустимые форматы файла: JPG, PNG, PDF, DOC, DOCX.")
    if uploaded.size <= 0:
        raise ValidationError("Загруженный файл пуст.")
    if uploaded.size > settings.MAX_CONTEST_WORK_UPLOAD:
        limit_mb = settings.MAX_CONTEST_WORK_UPLOAD // (1024 * 1024)
        raise ValidationError(f"Размер файла не должен превышать {limit_mb} МБ.")

    pos = uploaded.tell() if hasattr(uploaded, "tell") else None
    try:
        header = uploaded.read(16)
    finally:
        if pos is not None and hasattr(uploaded, "seek"):
            uploaded.seek(pos)
    if ext in {".mp4", ".mov"}:
        valid_signature = len(header) >= 8 and header[4:8] == b"ftyp"
    elif ext == ".avi":
        valid_signature = header.startswith(b"RIFF") and header[8:12] == b"AVI "
    else:
        signatures = MAGIC_SIGNATURES.get(ext, ())
        valid_signature = any(header.startswith(sig) for sig in signatures)
    if not valid_signature:
        raise ValidationError(
            "Содержимое файла не соответствует выбранному формату (JPG, PNG, PDF, DOC, DOCX, MP4, MOV или AVI)."
        )


def build_contest_choices(lang: str) -> list[tuple[str, object]]:
    """Формирует список вариантов «Конкурс / Номинация» для выпадающего списка."""
    choices: list[tuple[str, object]] = [("", "— Выберите конкурс и номинацию —" if lang == i18n.LANG_RU else "— Куонкуруһу уонна номинацияны талыҥ —")]
    contests = Contest.objects.published().prefetch_related("nominations")
    for contest in contests:
        title = contest.title(lang)
        fee_label = f"{contest.fee:.0f} ₽"
        nominations = list(contest.nominations.all())
        if nominations:
            group_items = [(f"n:{nom.pk}", f"{nom.name(lang)} ({fee_label})") for nom in nominations]
            choices.append((title, group_items))
        else:
            choices.append((f"c:{contest.pk}", f"{title} ({fee_label})"))
    return choices


class ContestApplicationForm(forms.Form):
    applicant_type = forms.ChoiceField(
        choices=ContestApplication.APPLICANT_TYPE_CHOICES,
        initial=ContestApplication.APPLICANT_REPRESENTATIVE,
        widget=forms.RadioSelect,
    )
    applicant_full_name = forms.CharField(max_length=200)
    applicant_phone = forms.CharField(max_length=32)
    applicant_email = forms.EmailField(max_length=254)
    locality = forms.CharField(max_length=200)

    participant_full_name = forms.CharField(max_length=200, required=False)
    participant_age_or_birth = forms.CharField(max_length=60, required=False)
    study_or_work_place = forms.CharField(max_length=255, required=False)
    supervisor_name = forms.CharField(max_length=500, required=False)

    contest_choice = forms.ChoiceField(required=True)
    work_title = forms.CharField(max_length=255)
    work_file = forms.FileField(required=True)

    # Все чекбоксы по умолчанию НЕ отмечены!
    consent_personal_data = forms.BooleanField(required=False, initial=False)
    consent_dissemination = forms.BooleanField(required=False, initial=False)
    consent_news = forms.BooleanField(required=False, initial=False)

    # Ловушка для ботов (скрыта от пользователей)
    website = forms.CharField(required=False)

    def __init__(self, *args, lang: str = i18n.LANG_RU, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.lang = lang
        self.fields["contest_choice"].choices = build_contest_choices(lang)

        self.fields["applicant_full_name"].widget.attrs.update({
            "placeholder": "Например: Иванова Мария Петровна",
            "autocomplete": "name",
        })
        self.fields["applicant_phone"].widget.attrs.update({
            "type": "tel",
            "placeholder": "+7 (___) ___-__-__",
            "autocomplete": "tel",
            "data-phone-mask": "1",
            "inputmode": "tel",
        })
        self.fields["applicant_email"].widget.attrs.update({
            "type": "email",
            "placeholder": "example@mail.ru",
            "autocomplete": "email",
        })
        self.fields["locality"].widget.attrs.update({
            "placeholder": "г. Якутск / с. Майя, Мегино-Кангаласский улус",
        })
        self.fields["participant_full_name"].widget.attrs.update({
            "placeholder": "Иванов Айаал Сергеевич",
        })
        self.fields["participant_age_or_birth"].widget.attrs.update({
            "placeholder": "9 лет или 14.05.2017",
        })
        self.fields["study_or_work_place"].widget.attrs.update({
            "placeholder": "МОБУ СОШ № 17 г. Якутска, 3 «А» класс",
        })
        self.fields["supervisor_name"].widget.attrs.update({
            "placeholder": "Сидорова Анна Николаевна, учитель",
        })
        self.fields["work_title"].widget.attrs.update({
            "placeholder": "Мой родной край — Якутия",
        })
        self.fields["work_file"].widget.attrs.update({
            "accept": ".jpg,.jpeg,.png,.pdf,.doc,.docx,.mp4,.mov,.avi",
        })
        self.fields["website"].widget.attrs.update({
            "tabindex": "-1",
            "autocomplete": "off",
            "aria-hidden": "true",
        })

    def clean_website(self) -> str:
        value = self.cleaned_data.get("website", "").strip()
        if value:
            raise ValidationError("Обнаружена автоматическая отправка.")
        return ""

    def clean_applicant_phone(self) -> str:
        return _normalize_ru_phone(self.cleaned_data.get("applicant_phone", ""))

    def clean_work_file(self):
        uploaded = self.cleaned_data.get("work_file")
        if uploaded:
            _validate_work_file(uploaded)
        return uploaded

    def clean_consent_personal_data(self) -> bool:
        accepted = bool(self.cleaned_data.get("consent_personal_data"))
        if not accepted:
            raise ValidationError(
                "Необходимо ознакомиться с документами и поставить отметку о согласии на обработку персональных данных."
            )
        return accepted

    def clean_supervisor_name(self) -> str:
        parts: list[str] = []
        primary = (self.cleaned_data.get("supervisor_name") or "").strip()
        if primary:
            parts.append(primary)
        if hasattr(self.data, "getlist"):
            for extra in self.data.getlist("supervisor_extra"):
                val = (extra or "").strip()
                if val:
                    parts.append(val)
        combined = "; ".join(parts)
        if len(combined) > 500:
            raise ValidationError("Суммарная длина списка руководителей не должна превышать 500 символов.")
        return combined

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()
        applicant_type = cleaned.get("applicant_type")
        if applicant_type == ContestApplication.APPLICANT_REPRESENTATIVE:
            if not (cleaned.get("participant_full_name") or "").strip():
                self.add_error("participant_full_name", "Укажите ФИО ребёнка / участника.")
            if not (cleaned.get("participant_age_or_birth") or "").strip():
                self.add_error("participant_age_or_birth", "Укажите дату рождения или возраст участника.")
        else:
            cleaned["participant_full_name"] = ""

        choice_raw = cleaned.get("contest_choice", "")
        if choice_raw:
            contest = None
            nomination = None
            if choice_raw.startswith("n:"):
                try:
                    nom_id = int(choice_raw[2:])
                    nomination = Nomination.objects.select_related("contest").get(
                        pk=nom_id, contest__is_published=True)
                    contest = nomination.contest
                except (ValueError, Nomination.DoesNotExist):
                    self.add_error("contest_choice", "Выбранная номинация не найдена.")
            elif choice_raw.startswith("c:"):
                try:
                    contest_id = int(choice_raw[2:])
                    contest = Contest.objects.published().get(pk=contest_id)
                except (ValueError, Contest.DoesNotExist):
                    self.add_error("contest_choice", "Выбранный конкурс не найден.")
            else:
                self.add_error("contest_choice", "Выберите конкурс и номинацию из списка.")
            cleaned["contest"] = contest
            cleaned["nomination"] = nomination

        return cleaned
