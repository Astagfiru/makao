from django.contrib import admin

from .models import Contest, Nomination


class NominationInline(admin.TabularInline):
    model = Nomination
    extra = 0


@admin.register(Contest)
class ContestAdmin(admin.ModelAdmin):
    list_display = ("title_ru", "starts_on", "ends_on", "fee", "is_demo", "is_published")
    list_filter = ("is_demo", "is_published")
    search_fields = ("title_ru", "title_sah", "summary_ru")
    prepopulated_fields = {"slug": ("title_ru",)}
    inlines = (NominationInline,)
    save_on_top = True
