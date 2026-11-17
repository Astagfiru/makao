from django.contrib import admin
from django.http import HttpRequest, HttpResponseRedirect
from django.urls import reverse

from .models import SINGLETON_ID, EditorProfile, Publication


@admin.register(EditorProfile)
class EditorProfileAdmin(admin.ModelAdmin):
    fields = ("name", "short_name", "regalia", "interests", "bio", "bio_sah", "photo", "library_url")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return not EditorProfile.objects.exists()

    def has_delete_permission(self, request: HttpRequest, obj: EditorProfile | None = None) -> bool:
        return False

    def changelist_view(self, request: HttpRequest, extra_context: dict | None = None):
        """Запись одна — сразу открываем её, без списка."""
        EditorProfile.load()
        return HttpResponseRedirect(reverse("admin:column_editorprofile_change", args=[SINGLETON_ID]))


@admin.register(Publication)
class PublicationAdmin(admin.ModelAdmin):
    list_display = ("title", "year", "category", "has_pdf", "is_published")
    list_filter = ("category", "year", "is_published")
    list_editable = ("is_published",)
    search_fields = ("title", "citation", "keywords")
    save_on_top = True
    fieldsets = (
        (None, {"fields": ("category", "title", "year", "venue", "citation", "lead")}),
        ("Страница работы", {"fields": ("annotation", "keywords", "contents", "lang")}),
        ("Файлы и ссылки", {"fields": ("pdf", "cover", "doi", "link_url", "link_label")}),
        ("Показ", {"fields": ("is_published", "order", "slug")}),
    )

    @admin.display(description="PDF", boolean=True)
    def has_pdf(self, publication: Publication) -> bool:
        return bool(publication.pdf)
