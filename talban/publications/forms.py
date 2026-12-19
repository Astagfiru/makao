"""Forms for pay-first article publication flow."""
from __future__ import annotations

from pathlib import Path

from django import forms
from django.conf import settings

from articles.models import Rubric


class StartPublicationForm(forms.Form):
    author_full_name = forms.CharField(
        label="ФИО автора полностью",
        max_length=150,
        widget=forms.TextInput(attrs={"placeholder": "Например: Иванова Мария Петровна", "autocomplete": "name"}),
        help_text="Именно это имя будет указано под статьёй и в именном сертификате.",
    )
    author_phone = forms.CharField(
        label="Контактный телефон",
        max_length=32,
        widget=forms.TextInput(
            attrs={
                "type": "tel",
                "placeholder": "+7 (___) ___-__-__",
                "autocomplete": "tel",
                "inputmode": "tel",
                "data-phone-mask": "1",
            }
        ),
        help_text="Для оперативной связи по вопросам публикации. На сайте не публикуется.",
    )
    author_email = forms.EmailField(
        label="Электронная почта (e-mail)",
        widget=forms.EmailInput(attrs={"placeholder": "author@example.ru", "autocomplete": "email"}),
        help_text="Сюда придёт персональная ссылка на личный кабинет, а после публикации — сертификат.",
    )
    author_position = forms.CharField(
        label="Должность (по желанию)",
        max_length=160,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Например: учитель родного языка и литературы"}),
    )
    author_institution = forms.CharField(
        label="Образовательное учреждение / город (по желанию)",
        max_length=220,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Например: МБОУ «СОШ № 2», г. Якутск"}),
    )
    rubric = forms.ModelChoiceField(
        label="Рубрика сайта",
        queryset=Rubric.objects.all(),
        required=False,
        empty_label="Статьи наших читателей",
        help_text="В этом разделе появится ваша статья после публикации.",
    )
    offer_accepted = forms.BooleanField(
        label="Я принимаю условия публичной оферты, правила модерации и возврата средств",
        required=True,
        initial=False,
    )
    consent_personal_data = forms.BooleanField(
        label="Я даю согласие на обработку моих персональных данных в соответствии со ст. 9 № 152-ФЗ",
        required=True,
        initial=False,
    )
    consent_dissemination = forms.BooleanField(
        label="Я даю отдельное согласие на публикацию (распространение) моих ФИО, должности и учреждения в статье и сертификате на сайте talban.ru (ст. 10.1 № 152-ФЗ)",
        required=True,
        initial=False,
    )

    def __init__(self, *args, lang: str = "ru", **kwargs) -> None:
        super().__init__(*args, **kwargs)
        default_rubric = Rubric.objects.filter(slug="stati-nashih-chitatelej").first() or Rubric.objects.filter(
            name="Статьи наших читателей"
        ).first()
        if default_rubric and not self.is_bound:
            self.fields["rubric"].initial = default_rubric.pk
        if lang == "sah":
            self.fields["author_full_name"].label = "Ааптар толору аата (ААА)"
            self.fields["author_full_name"].help_text = "Бу аат ыстатыйа анныгар уонна сэртипикээккэ суруллар."
            self.fields["author_phone"].label = "Сибээс төлөпүөнэ"
            self.fields["author_phone"].help_text = "Ыстатыйа боппуруостарыгар сибээстэһэргэ. Сайтка көстүбэт."
            self.fields["author_email"].label = "Электроннай почта (e-mail)"
            self.fields["author_email"].help_text = "Манна тус кабинет ссылката уонна бэлэм сэртипикээт кэлэр."
            self.fields["author_position"].label = "Дуоһунаһа (баҕа өттүнэн)"
            self.fields["author_position"].widget.attrs["placeholder"] = "Холобур: төрөөбүт тыл учуутала"
            self.fields["author_institution"].label = "Үөрэх тэрилтэтэ / куорат (баҕа өттүнэн)"
            self.fields["author_institution"].widget.attrs["placeholder"] = "Холобур: Дьокуускай к. 2 №-дээх оскуолата"
            self.fields["rubric"].label = "Сайт рубриката"
            self.fields["rubric"].empty_label = "Сөптөөх рубриканы тал"
            self.fields["rubric"].help_text = "Бу салааҕа эһиги ыстатыйаҕыт тахсыаҕа."

    def clean_author_phone(self) -> str:
        raw = (self.cleaned_data.get("author_phone") or "").strip()
        digits = "".join(ch for ch in raw if ch.isdigit())
        if len(digits) < 10:
            raise forms.ValidationError("Укажите корректный номер телефона (минимум 10 цифр).")
        return raw


class UploadDocumentForm(forms.Form):
    cover_image = forms.ImageField(
        label="Обложка статьи (горизонтальное фото)",
        required=True,
        widget=forms.ClearableFileInput(
            attrs={"accept": ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp", "data-pub-cover-input": "1"}
        ),
        help_text="Обязательное фото для карточки статьи на главной странице (JPG, PNG или WebP, до 15 МБ). Лучше всего подходит горизонтальное фото (например, 16:10 или 4:3, от 600×360 px).",
    )
    source_file = forms.FileField(
        label="Файл статьи (.docx или .pdf)",
        required=False,
        widget=forms.ClearableFileInput(attrs={"accept": ".docx,.pdf", "data-pub-file-input": "1"}),
        help_text="Word (.docx) — лучший вариант, картинки перенесутся автоматически. Для PDF нужен текстовый слой (не скан).",
    )
    manual_title = forms.CharField(
        label="Заголовок статьи (если вставляете текст вручную)",
        max_length=280,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Название вашей статьи"}),
    )
    manual_text = forms.CharField(
        label="Или вставьте текст статьи вручную",
        required=False,
        widget=forms.Textarea(attrs={"rows": 10, "placeholder": "Вставьте или напишите текст статьи (от 300 знаков)..."}),
    )

    def __init__(self, *args, has_existing_cover: bool = False, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        if has_existing_cover:
            self.fields["cover_image"].required = False
            self.fields["cover_image"].help_text = "Обложка уже загружена. Выберите новое фото, только если хотите заменить её."

    def clean_cover_image(self):
        uploaded = self.cleaned_data.get("cover_image")
        if not uploaded:
            return None
        ext = Path(uploaded.name).suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise forms.ValidationError("Для обложки подходят только изображения JPG, PNG или WebP.")
        if uploaded.size > settings.MAX_IMAGE_UPLOAD:
            limit_mb = settings.MAX_IMAGE_UPLOAD // (1024 * 1024)
            raise forms.ValidationError(f"Обложка больше {limit_mb} МБ. Выберите фото меньшего размера.")
        width = getattr(uploaded.image, "width", 0)
        height = getattr(uploaded.image, "height", 0)
        if width < 300 or height < 200:
            raise forms.ValidationError("Изображение слишком маленькое (нужно не менее 300×200 пикселей).")
        if width * height > 25_000_000:
            raise forms.ValidationError("Изображение слишком большое по разрешению (максимум 25 мегапикселей).")
        return uploaded

    def clean_source_file(self):
        uploaded = self.cleaned_data.get("source_file")
        if not uploaded:
            return None
        ext = Path(uploaded.name).suffix.lower()
        if ext not in {".docx", ".pdf"}:
            raise forms.ValidationError("Пожалуйста, выберите файл с расширением .docx или .pdf.")
        if uploaded.size > settings.PUBLICATION_MAX_UPLOAD:
            limit_mb = settings.PUBLICATION_MAX_UPLOAD // (1024 * 1024)
            raise forms.ValidationError(f"Файл больше {limit_mb} МБ. Уменьшите размер изображений и загрузите снова.")
        return uploaded

    def clean(self):
        cleaned = super().clean()
        source_file = cleaned.get("source_file")
        manual_text = (cleaned.get("manual_text") or "").strip()
        if not source_file and not manual_text:
            raise forms.ValidationError("Загрузите файл (.docx / .pdf) или вставьте текст статьи в поле ниже.")
        return cleaned


class DraftEditForm(forms.Form):
    draft_title = forms.CharField(
        label="Заголовок статьи",
        max_length=280,
    )
    draft_lead = forms.CharField(
        label="Краткое описание (1–2 предложения для карточки)",
        max_length=380,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    rubric = forms.ModelChoiceField(
        label="Рубрика",
        queryset=Rubric.objects.all(),
        empty_label=None,
    )
    draft_html = forms.CharField(
        label="Текст статьи (HTML)",
        widget=forms.Textarea(attrs={"rows": 16}),
    )
