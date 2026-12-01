from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

@require_safe
def contest_list(request: HttpRequest) -> HttpResponse:
    return render(request, "contests/list.html")


@require_safe
def contest_detail(request: HttpRequest, slug: str) -> HttpResponse:
    raise Http404("Конкурс временно недоступен")


@require_safe
def demo_application(request: HttpRequest, slug: str) -> HttpResponse:
    raise Http404("Заявки временно недоступны")


@require_safe
def documents(request: HttpRequest) -> HttpResponse:
    raise Http404("Документы временно недоступны")


@require_safe
def document_detail(request: HttpRequest, document: str) -> HttpResponse:
    raise Http404("Документ не найден")
