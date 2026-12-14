from django.conf import settings
from django.core.paginator import Page, Paginator
from django.db.models import QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from contests.models import Contest

from .models import Article, Rubric, menu_rubrics

HOME_FRESH = 4
RUBRIC_CARDS = 3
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
    """Платные приоритетные публикации, затем карусель, свежие материалы и блоки рубрик."""
    paid_priority = list(_published().filter(is_paid_priority=True).order_by("-published_at", "-id")[:6])
    paid_ids = {article.pk for article in paid_priority}
    latest = list(_published().exclude(pk__in=paid_ids)[:1 + HOME_FRESH])
    shown = paid_ids | {article.pk for article in latest}
    rubrics = menu_rubrics()
    carousel_rubric = next((item for item in rubrics if item.slug == settings.HOME_CAROUSEL_RUBRIC), None)
    carousel = []
    if carousel_rubric:  # в карусель — только материалы с фото: без картинки слайд выглядит пустым
        carousel = list(
            _published()
            .filter(rubrics=carousel_rubric)
            .exclude(cover="")
            .exclude(pk__in=paid_ids)[:settings.HOME_CAROUSEL_SIZE]
        )
    sections = []
    for rubric in rubrics:
        if not rubric.article_count or (carousel and rubric == carousel_rubric):
            continue
        articles = list(_published().filter(rubrics=rubric).exclude(pk__in=shown)[:RUBRIC_CARDS])
        if articles:
            sections.append({"rubric": rubric, "articles": articles})
    active_contest = Contest.objects.published().prefetch_related("nominations").first()
    return render(request, "articles/home.html", {
        "active_contest": active_contest,
        "publication_fee_rub": settings.PUBLICATION_FEE_RUB,
        "paid_priority": paid_priority,
        "lead": latest[0] if latest else None,
        "fresh": latest[1:],
        "carousel_rubric": carousel_rubric,
        "carousel": carousel,
        "sections": sections,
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
    return render(request, "articles/search.html", {"query": query, "page": page, "too_short": too_short})
