import datetime as dt

from django.contrib.sitemaps import Sitemap
from django.db.models import QuerySet
from django.urls import reverse

from column.models import Publication

from .models import Article, Rubric


class ArticleSitemap(Sitemap):
    changefreq = "monthly"
    priority = 0.7

    def items(self) -> QuerySet[Article]:
        return Article.objects.published()

    def lastmod(self, item: Article) -> dt.datetime:
        return item.updated_at


class RubricSitemap(Sitemap):
    changefreq = "weekly"
    priority = 0.6

    def items(self) -> QuerySet[Rubric]:
        return Rubric.objects.filter(show_in_menu=True)


class PublicationSitemap(Sitemap):
    changefreq = "yearly"
    priority = 0.6

    def items(self) -> QuerySet[Publication]:
        return Publication.objects.published().with_page()


class StaticSitemap(Sitemap):
    changefreq = "weekly"
    priority = 0.5

    def items(self) -> list[str]:
        return ["articles:home", "column:home", "contests:list", "contests:documents", "articles:list", "core:about", "core:privacy"]

    def location(self, item: str) -> str:
        return reverse(item)


SITEMAPS = {"articles": ArticleSitemap, "rubrics": RubricSitemap, "publications": PublicationSitemap,
            "pages": StaticSitemap}
