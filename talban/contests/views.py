from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .models import Contest

DOCUMENTS = {"oferta", "personal-data", "soglasie"}


def visible_contests(request: HttpRequest):
    return Contest.objects.all() if request.user.is_staff else Contest.objects.published()


@require_safe
def contest_list(request: HttpRequest) -> HttpResponse:
    return render(request, "contests/list.html", {"contests": visible_contests(request)})


@require_safe
def contest_detail(request: HttpRequest, slug: str) -> HttpResponse:
    contest = get_object_or_404(visible_contests(request).prefetch_related("nominations"), slug=slug)
    return render(request, "contests/detail.html", {"contest": contest})


@require_safe
def demo_application(request: HttpRequest, slug: str) -> HttpResponse:
    contest = get_object_or_404(visible_contests(request), slug=slug, is_demo=True)
    return render(request, "contests/demo_application.html", {"contest": contest})


@require_safe
def documents(request: HttpRequest) -> HttpResponse:
    return render(request, "contests/documents.html")


@require_safe
def document_detail(request: HttpRequest, document: str) -> HttpResponse:
    if document not in DOCUMENTS:
        raise Http404("Документ не найден")
    return render(request, f"contests/documents/{document}.html", {"document": document})
