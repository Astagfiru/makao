from django import forms
from django.contrib import admin
from django.db import models
from django.db.models import Count, QuerySet
from django.http import HttpRequest

from .models import Article, Rubric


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


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("title", "rubric_names", "kind", "published_at", "is_published")
    list_filter = ("is_published", "rubrics", "kind")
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
        ("Публикация", {"fields": ("is_published", "published_at", "slug")}),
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

    @admin.action(description="Опубликовать выбранные")
    def publish(self, request: HttpRequest, queryset: QuerySet[Article]) -> None:
        self.message_user(request, f"Опубликовано: {queryset.update(is_published=True)}")

    @admin.action(description="Скрыть выбранные с сайта")
    def unpublish(self, request: HttpRequest, queryset: QuerySet[Article]) -> None:
        self.message_user(request, f"Скрыто: {queryset.update(is_published=False)}")
