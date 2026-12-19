from django.conf import settings
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path, re_path
from django.views.static import serve

from articles.sitemaps import SITEMAPS

urlpatterns = [
    path("admin/", admin.site.urls),
    path("ckeditor5/", include("django_ckeditor_5.urls")),
    path("sitemap.xml", sitemap, {"sitemaps": SITEMAPS}, name="sitemap"),
    path("", include("core.urls")),
    path("", include("column.urls")),
    path("", include("contests.urls")),
    path("", include("publications.urls")),
    path("", include("courses.urls")),
    path("", include("articles.urls")),
]

if settings.SERVE_MEDIA:
    # Только для запуска на своём компьютере: на сервере файлы из /media/ отдаёт Caddy.
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})]

handler404 = "core.views.page_not_found"
