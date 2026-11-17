from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from articles.models import Article

from .models import EditorProfile, Publication

OTHER_WORKS = 3
# Порядок разделов в полном списке — как в списке публикаций автора
LIST_ORDER = (Publication.Category.BOOK, Publication.Category.JOURNAL, Publication.Category.COLLECTION)
LIST_TITLES = {
    Publication.Category.BOOK: "column.cat.book",
    Publication.Category.JOURNAL: "column.cat.journal",
    Publication.Category.COLLECTION: "column.cat.collection",
}


def column_articles():
    return (Article.objects.published().filter(editor_column=True)
            .prefetch_related("rubrics"))


@require_safe
def column_home(request: HttpRequest) -> HttpResponse:
    """Об авторе → научные статьи → книги → заметки на сайте → полный список публикаций."""
    profile = EditorProfile.load()
    publications = list(Publication.objects.published())
    with_page = [item for item in publications if item.has_page]
    groups = [{"key": LIST_TITLES[category], "items": [item for item in publications if item.category == category]}
              for category in LIST_ORDER]
    return render(request, "column/home.html", {
        "profile": profile,
        "bio_html": profile.bio_for(getattr(request, "ui_lang", "")),
        "science": [item for item in with_page if item.category != Publication.Category.BOOK],
        "books": [item for item in with_page if item.category == Publication.Category.BOOK],
        "notes": list(column_articles()),
        "groups": [group for group in groups if group["items"]],
    })


@require_safe
def publication_detail(request: HttpRequest, slug: str) -> HttpResponse:
    # Работы без PDF, аннотации и оглавления есть только в списке — пустая страница никому не нужна.
    visible = Publication.objects.all() if request.user.is_staff else Publication.objects.published()
    publication = get_object_or_404(visible.with_page(), slug=slug)
    others = (Publication.objects.published().with_page().exclude(pk=publication.pk)
              .filter(category=publication.category)[:OTHER_WORKS])
    return render(request, "column/detail.html", {
        "profile": EditorProfile.load(),
        "publication": publication,
        "others": others,
    })
