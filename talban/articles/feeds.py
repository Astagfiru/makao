import datetime as dt

from django.contrib.syndication.views import Feed
from django.db.models import QuerySet

from core.models import SiteSettings

from .models import Article

FEED_SIZE = 20


class LatestArticlesFeed(Feed):
    """RSS-лента: последние материалы сайта."""

    link = "/"

    def title(self) -> str:
        return SiteSettings.load().site_name

    def description(self) -> str:
        return SiteSettings.load().tagline_ru

    def items(self) -> QuerySet[Article]:
        return Article.objects.published()[:FEED_SIZE]

    def item_title(self, item: Article) -> str:
        return item.title

    def item_description(self, item: Article) -> str:
        return item.excerpt

    def item_pubdate(self, item: Article) -> dt.datetime:
        return item.published_at
