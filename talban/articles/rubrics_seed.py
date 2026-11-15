"""Рубрики старого сайта «Саха этигэн тыла». Названия перенесены как есть, порядок — как они создавались."""
from dataclasses import dataclass

from .models import Rubric


@dataclass(frozen=True)
class RubricSeed:
    legacy_id: int
    slug: str
    name: str
    order: int
    description_ru: str = ""
    description_sah: str = ""
    show_in_menu: bool = True


RUBRIC_SEEDS = (
    RubricSeed(3, "sakhalyy-sangarabyt-suruyabyt", "Сахалыы саҥарабыт, суруйабыт", 10,
               "Говорим и пишем по-якутски", "Тылбыт ыраас буоларын туһугар"),
    RubricSeed(4, "tyl-uonna-literatura", "Тыл уонна литература", 20,
               "Язык и литература", "Айымньылар, суруйааччылар, тыл үөрэҕэ"),
    RubricSeed(5, "khappar", "Хаппар", 30,
               "Обо всём понемногу: история, обычаи, ремёсла", "Араас тиэмэ: устуоруйа, үгэс, уус-уран оҥоһук"),
    RubricSeed(6, "sonunnar", "Сонуннар", 40, "Новости", "Туох буолла, туох буолуохтаах"),
    RubricSeed(7, "ytyk-bakhsy", "Ытык Бахсы", 50),
    RubricSeed(9, "video", "Видео yt", 60, "Лекции и встречи на видео", "Лекциялар уонна көрсүһүүлэр"),
    RubricSeed(10, "audio", "Аудио", 70, "Рассказы, сказки и беседы в записи",
               "Кэпсээннэр, остуоруйалар, кэпсэтиилэр"),
    RubricSeed(11, "narody-severa", "Коренные малочисленные народы Севера", 80,
               "Языки и культура эвенов, эвенков, юкагиров, долган, чукчей",
               "Хотугу аҕыйах ахсааннаах төрүт омуктар"),
    # Две старые записи без рубрики: раздел есть, но в меню не показывается.
    RubricSeed(1, "bez-rubriki", "Без рубрики", 990, show_in_menu=False),
)


def ensure_rubrics() -> dict[int, Rubric]:
    """Создаёт недостающие рубрики. Уже существующие не трогает — их могли поправить в админке."""
    rubrics = {}
    for seed in RUBRIC_SEEDS:
        rubric, _created = Rubric.objects.get_or_create(
            legacy_id=seed.legacy_id,
            defaults={
                "slug": seed.slug, "name": seed.name, "order": seed.order,
                "description_ru": seed.description_ru, "description_sah": seed.description_sah,
                "show_in_menu": seed.show_in_menu,
            },
        )
        rubrics[seed.legacy_id] = rubric
    return rubrics
