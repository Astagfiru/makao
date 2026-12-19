from django.contrib import admin
from django.http import HttpRequest

from .models import SINGLETON_ID, PageView, SiteSettings, UiString

admin.site.site_header = "Талбан — управление сайтом"
admin.site.site_title = "Талбан"
admin.site.index_title = "Что хотите изменить?"


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Название и главная страница", {
            "fields": ("site_name", "tagline_ru", "tagline_sah", "intro_ru", "intro_sah")}),
        ("Страница «О сайте»", {"fields": ("about_ru", "about_sah")}),
        ("Связь", {
            "description": "Пустые поля на сайте не показываются.",
            "fields": ("phone", "email", "vk_url", "telegram_url", "youtube_url", "owner_line")}),
        ("Реквизиты организатора конкурсов и оператора ПДн", {
            "description": "Выводятся на странице «О сайте», в Политике ПДн, Оферте и формах согласий.",
            "fields": ("operator_name", "operator_inn", "operator_ogrnip", "operator_address", "operator_email")}),
        ("Боковая колонка", {"fields": ("featured_videos",)}),
        ("Поисковики", {
            "description": "Коды из Яндекс.Вебмастера и Google Search Console: так они убеждаются, что сайт ваш.",
            "fields": ("yandex_verification", "google_verification")}),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return not SiteSettings.objects.filter(pk=SINGLETON_ID).exists()

    def has_delete_permission(self, request: HttpRequest, obj: SiteSettings | None = None) -> bool:
        return False


@admin.register(UiString)
class UiStringAdmin(admin.ModelAdmin):
    list_display = ("key", "ru", "sah")
    list_editable = ("ru", "sah")
    search_fields = ("key", "ru", "sah")
    list_per_page = 100

    def get_readonly_fields(self, request: HttpRequest, obj: UiString | None = None) -> tuple[str, ...]:
        return ("key",) if obj else ()

    def has_delete_permission(self, request: HttpRequest, obj: UiString | None = None) -> bool:
        return False


@admin.register(PageView)
class PageViewAdmin(admin.ModelAdmin):
    list_display = ("path", "views", "updated_at")
    search_fields = ("path",)
    ordering = ("-views",)
