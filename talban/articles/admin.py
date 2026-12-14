from django import forms
from django.contrib import admin
from django.core.cache import cache
from django.db import models
from django.db.models import Count, QuerySet
from django.http import HttpRequest
from django.utils import timezone

from .models import MENU_CACHE_KEY, Article, Rubric


@admin.register(Rubric)
class RubricAdmin(admin.ModelAdmin):
    list_display = ("name", "order", "show_in_menu", "materials")
    list_editable = ("order", "show_in_menu")
    fields = ("name", "description_ru", "description_sah", "order", "show_in_menu", "slug")

    def get_queryset(self, request: HttpRequest) -> QuerySet[Rubric]:
        return super().get_queryset(request).annotate(total=Count("articles"))

    @admin.display(description="Материалов", ordering="total")
    def materials(self, rubric: Rubric) -> int:
        return rubric.total

    def has_delete_permission(self, request: HttpRequest, obj: Rubric | None = None) -> bool:
        """Рубрику с материалами удалить нельзя: сначала перенесите материалы в другую."""
        if obj is not None and obj.articles.exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request: HttpRequest) -> dict:
        """Удаление «пачкой» обошло бы проверку выше, поэтому рубрики удаляются только по одной."""
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("title", "rubric_names", "kind", "published_at", "is_published")
    list_filter = ("is_published", "is_paid_priority", "editor_column", "rubrics", "kind")
    list_per_page = 50
    date_hierarchy = "published_at"
    search_fields = ("title",)
    search_help_text = "Поиск по заголовку, автору и тексту"
    save_on_top = True
    actions = ("publish", "unpublish")
    formfield_overrides = {models.ManyToManyField: {"widget": forms.CheckboxSelectMultiple}}
    fieldsets = (
        (None, {"fields": ("title", "rubrics", "body")}),
        ("Обложка, видео и аудио", {"fields": ("cover", "cover_alt", "video_url", "audio")}),
        ("Подпись и карточка", {"fields": ("author_name", "lead")}),
        ("Публикация", {"fields": ("is_published", "is_paid_priority", "editor_column", "published_at", "slug")}),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[Article]:
        return super().get_queryset(request).prefetch_related("rubrics")

    def get_search_results(self, request: HttpRequest, queryset: QuerySet[Article],
                           search_term: str) -> tuple[QuerySet[Article], bool]:
        """Ищет по подготовленному тексту строчными буквами: SQLite иначе не находит «Саха» по «саха»."""
        for word in search_term.lower().split():
            queryset = queryset.filter(search_text__contains=word)
        return queryset, False

    @admin.display(description="Рубрики")
    def rubric_names(self, article: Article) -> str:
        return ", ".join(rubric.name for rubric in article.rubrics.all())

    @staticmethod
    def _set_published(queryset: QuerySet[Article], is_published: bool) -> int:
        """Меняет статус сразу у многих материалов и обновляет то, что обычно обновляет сохранение."""
        changed = queryset.update(is_published=is_published, updated_at=timezone.now())
        cache.delete(MENU_CACHE_KEY)  # в меню — число опубликованных материалов
        return changed

    @admin.action(description="Опубликовать выбранные")
    def publish(self, request: HttpRequest, queryset: QuerySet[Article]) -> None:
        self.message_user(request, f"Опубликовано: {self._set_published(queryset, True)}")

    @admin.action(description="Скрыть выбранные с сайта")
    def unpublish(self, request: HttpRequest, queryset: QuerySet[Article]) -> None:
        self.message_user(request, f"Скрыто: {self._set_published(queryset, False)}")
