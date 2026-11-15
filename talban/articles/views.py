import random

from django.conf import settings
from django.core.paginator import Page, Paginator
from django.db.models import QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .models import SAKHA_LETTERS, Article, Rubric

HOME_LATEST = 9
HERO_PRINTS = 2
HOME_WALL = 6
HOME_VIDEO = 4
RELATED_COUNT = 3


def _published() -> QuerySet[Article]:
    return Article.objects.published().prefetch_related("rubrics")


def _page(request: HttpRequest, queryset: QuerySet[Article]) -> Page:
    """Страница списка. Неверный или слишком большой номер страницы — это 404, а не ошибка сервера."""
    paginator = Paginator(queryset, settings.ARTICLES_PER_PAGE)
    raw_number = request.GET.get("page", "1")
    if not (raw_number.isascii() and raw_number.isdigit()) or not 1 <= int(raw_number) <= paginator.num_pages:
        raise Http404("Нет такой страницы")
    return paginator.page(int(raw_number))


@require_safe
def home(request: HttpRequest) -> HttpResponse:
    latest = list(_published()[:HOME_LATEST])
    hero_prints = [article for article in latest if article.cover][:HERO_PRINTS]
    rest = [article for article in latest if article not in hero_prints]
    return render(request, "articles/home.html", {
        "hero_prints": hero_prints,
        # Буква на первой плитке меняется при каждом заходе на сайт.
        "hero_letter": random.choice(SAKHA_LETTERS),
        "sakha_letters": SAKHA_LETTERS,
        "side_article": rest[0] if rest else None,
        "wall": rest[1:1 + HOME_WALL],
        "videos": _published().filter(kind=Article.Kind.VIDEO).exclude(cover="")[:HOME_VIDEO],
        "totals": {
            "materials": Article.objects.published().count(),
            "audio": Article.objects.published().filter(kind=Article.Kind.AUDIO).count(),
            "video": Article.objects.published().filter(kind=Article.Kind.VIDEO).count(),
        },
    })


@require_safe
def article_list(request: HttpRequest) -> HttpResponse:
    return render(request, "articles/list.html", {"page": _page(request, _published()), "rubric": None})


@require_safe
def rubric_detail(request: HttpRequest, slug: str) -> HttpResponse:
    rubric = get_object_or_404(Rubric, slug=slug)
    page = _page(request, _published().filter(rubrics=rubric))
    return render(request, "articles/list.html", {"page": page, "rubric": rubric})


@require_safe
def article_detail(request: HttpRequest, slug: str) -> HttpResponse:
    # Редактор видит и черновики — чтобы проверить материал до публикации.
    visible = Article.objects.all() if request.user.is_staff else Article.objects.published()
    article = get_object_or_404(visible.prefetch_related("rubrics"), slug=slug)
    rubric = article.main_rubric
    same_rubric = _published().filter(rubrics=rubric).exclude(pk=article.pk) if rubric else _published().none()
    return render(request, "articles/detail.html", {
        "article": article,
        "rubric": rubric,
        "video": article.video,
        "show_cover": bool(article.cover) and article.cover.url not in article.body,
        "related": same_rubric[:RELATED_COUNT],
        "newer": _published().filter(published_at__gt=article.published_at).order_by("published_at").first(),
        "older": _published().filter(published_at__lt=article.published_at).first(),
    })


@require_safe
def search(request: HttpRequest) -> HttpResponse:
    query = " ".join(request.GET.get("q", "").split())[:settings.SEARCH_MAX_LENGTH]
    too_short = bool(query) and len(query) < settings.SEARCH_MIN_LENGTH
    page = None
    if query and not too_short:
        results = _published()
        for word in query.lower().split():
            results = results.filter(search_text__contains=word)
        page = _page(request, results)
    return render(request, "articles/search.html", {
        "query": query, "page": page, "too_short": too_short, "sakha_letters": SAKHA_LETTERS})
