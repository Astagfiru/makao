"""Тесты материалов: модели, видео, картинки, страницы, поиск, админка, перенос из WordPress."""
import datetime as dt
import json
import re
import shutil
import tempfile
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.admin.sites import site as admin_site
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from PIL import Image

from articles.admin import RubricAdmin
from articles.images import thumb_url, to_webp
from articles.models import SAKHA_LETTERS, Article, Rubric, menu_rubrics
from articles.storage import EditorImageStorage, audio_path, cover_path, optimized_image
from articles.templatetags.media_tags import thumb
from articles.video import parse_video_url
from articles.wp_import import PostImporter

YOUTUBE_ID = "Iq-oEE65lv8"


def jpeg_bytes(width: int = 2400, height: int = 1200) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), "green").save(buffer, "JPEG")
    return buffer.getvalue()


def make_article(title: str = "Саха тыла", rubric: Rubric | None = None, **fields) -> Article:
    article = Article.objects.create(title=title, **fields)
    if rubric is not None:
        article.rubrics.add(rubric)
    return article


class MediaTestCase(TestCase):
    """Тесты, которым нужны файлы: вместо настоящей папки media используется временная."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.media_dir = Path(tempfile.mkdtemp(prefix="talban-test-media-"))
        cls.media_override = override_settings(MEDIA_ROOT=cls.media_dir)
        cls.media_override.enable()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.media_override.disable()
        shutil.rmtree(cls.media_dir, ignore_errors=True)
        super().tearDownClass()

    def setUp(self) -> None:
        cache.clear()


class VideoUrlTests(SimpleTestCase):
    def test_youtube_links_of_every_shape_give_privacy_player(self) -> None:
        links = (
            f"https://youtu.be/{YOUTUBE_ID}",
            f"https://youtu.be/{YOUTUBE_ID}?feature=shared",
            f"https://www.youtube.com/watch?v={YOUTUBE_ID}&t=10s",
            f"https://youtube.com/embed/{YOUTUBE_ID}",
            f"https://m.youtube.com/shorts/{YOUTUBE_ID}",
        )
        for link in links:
            embed = parse_video_url(link)
            self.assertIsNotNone(embed, link)
            self.assertEqual(embed.provider, "YouTube")
            self.assertTrue(embed.embed_url.startswith(f"https://www.youtube-nocookie.com/embed/{YOUTUBE_ID}"), link)

    def test_rutube_link(self) -> None:
        embed = parse_video_url("https://rutube.ru/video/0123456789abcdef0123456789abcdef/")
        self.assertEqual(embed.embed_url, "https://rutube.ru/play/embed/0123456789abcdef0123456789abcdef")

    def test_vk_links(self) -> None:
        for link in ("https://vk.com/video-123_456", "https://vkvideo.ru/video-123_456"):
            self.assertEqual(parse_video_url(link).embed_url, "https://vk.com/video_ext.php?oid=-123&id=456&hd=2")

    def test_not_a_video_gives_none(self) -> None:
        for link in ("https://www.youtube.com/channel/UCBxbBrz--hAvlAHbYcxmcsQ", "https://example.com/watch?v=1",
                     "javascript:alert(1)", "", "youtu.be/" + YOUTUBE_ID, "https://rutube.ru/video/short/",
                     "https://evil.example/youtu.be/" + YOUTUBE_ID):
            self.assertIsNone(parse_video_url(link), link)


class ArticleModelTests(MediaTestCase):
    def test_slug_is_made_from_title_in_latin(self) -> None:
        self.assertEqual(make_article("Олоҥхо туһунан").slug, "olongkho-tuhunan")

    def test_same_titles_get_different_slugs(self) -> None:
        first, second, third = (make_article("Сонун") for _ in range(3))
        self.assertEqual((first.slug, second.slug, third.slug), ("sonun", "sonun-2", "sonun-3"))

    def test_long_title_slug_fits_the_field(self) -> None:
        article = make_article("слово " * 60)
        self.assertLessEqual(len(article.slug), Article._meta.get_field("slug").max_length)

    def test_kind_is_detected_from_content(self) -> None:
        self.assertEqual(make_article(body="<p>Текст</p>").kind, "text")
        self.assertEqual(make_article(body='<audio controls src="/media/a.mp3"></audio>').kind, "audio")
        self.assertEqual(make_article(video_url=f"https://youtu.be/{YOUTUBE_ID}").kind, "video")

    def test_excerpt_prefers_lead_then_body(self) -> None:
        self.assertEqual(make_article(lead="Кратко", body="<p>Длинный текст</p>").excerpt, "Кратко")
        self.assertEqual(make_article(body="<p>Начало текста</p>").excerpt, "Начало текста")

    def test_search_text_is_lowercase_and_includes_author(self) -> None:
        article = make_article("САХА Тыла", author_name="Ангелина", body="<p>ОЛОҤХО</p>")
        self.assertEqual(article.search_text, article.search_text.lower())
        for word in ("саха", "ангелина", "олоҥхо"):
            self.assertIn(word, article.search_text)

    def test_body_is_cleaned_on_save(self) -> None:
        article = make_article(body='<p onclick="x()">Текст</p><script>alert(1)</script>')
        self.assertEqual(article.body, "<p>Текст</p>")

    def test_published_hides_drafts_and_future_materials(self) -> None:
        visible = make_article("Видно")
        make_article("Черновик", is_published=False)
        make_article("Завтра", published_at=timezone.now() + dt.timedelta(days=1))
        self.assertEqual(list(Article.objects.published()), [visible])

    def test_newest_material_goes_first(self) -> None:
        old = make_article("Старое", published_at=timezone.now() - dt.timedelta(days=5))
        new = make_article("Новое")
        self.assertEqual(list(Article.objects.published()), [new, old])

    def test_video_url_must_be_supported_service(self) -> None:
        article = Article(title="Видео", video_url="https://example.com/video")
        with self.assertRaises(ValidationError) as caught:
            article.full_clean(exclude=["rubrics"])
        self.assertIn("video_url", caught.exception.message_dict)

    def test_tile_letter_and_colour_are_stable(self) -> None:
        article = make_article()
        self.assertIn(article.tile_letter, SAKHA_LETTERS)
        self.assertEqual(article.tile_letter, Article.objects.get(pk=article.pk).tile_letter)
        self.assertIn(article.tile_colour, ("sky", "green", "red"))

    def test_cover_orientation(self) -> None:
        self.assertTrue(Article(cover_width=600, cover_height=800).cover_is_portrait)
        self.assertFalse(Article(cover_width=800, cover_height=600).cover_is_portrait)
        self.assertFalse(Article().cover_is_portrait)

    def test_main_rubric_follows_menu_order(self) -> None:
        late = Rubric.objects.create(name="Вторая", order=20)
        early = Rubric.objects.create(name="Первая", order=10)
        article = make_article()
        article.rubrics.set([late, early])
        self.assertEqual(article.main_rubric, early)
        self.assertIsNone(make_article("Без рубрики").main_rubric)

    def test_uploaded_cover_becomes_small_webp_with_size(self) -> None:
        upload = SimpleUploadedFile("Фото обложки.jpg", jpeg_bytes(), content_type="image/jpeg")
        article = make_article(cover=upload)
        self.assertTrue(article.cover.name.startswith("covers/"))
        self.assertTrue(article.cover.name.endswith(".webp"))
        self.assertRegex(Path(article.cover.name).name, r"^[a-z0-9-]+\.webp$")
        self.assertEqual((article.cover_width, article.cover_height), (settings.IMAGE_MAX_SIDE, 800))

    def test_saving_again_does_not_reprocess_cover(self) -> None:
        article = make_article(cover=SimpleUploadedFile("a.jpg", jpeg_bytes(), content_type="image/jpeg"))
        name = article.cover.name
        article.title = "Новый заголовок"
        article.save()
        self.assertEqual(article.cover.name, name)

    def test_too_big_audio_is_rejected(self) -> None:
        with override_settings(MAX_AUDIO_UPLOAD=10):
            article = Article(title="Аудио", audio=SimpleUploadedFile("a.mp3", b"x" * 11))
            with self.assertRaises(ValidationError) as caught:
                article.full_clean(exclude=["rubrics"])
        self.assertIn("audio", caught.exception.message_dict)

    def test_audio_with_wrong_extension_is_rejected(self) -> None:
        article = Article(title="Аудио", audio=SimpleUploadedFile("virus.exe", b"MZ"))
        with self.assertRaises(ValidationError) as caught:
            article.full_clean(exclude=["rubrics"])
        self.assertIn("audio", caught.exception.message_dict)


class RubricTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_rubric_slug_is_generated_and_unique(self) -> None:
        first = Rubric.objects.create(name="Тыл уонна литература")
        second = Rubric.objects.create(name="Тыл уонна литература")
        self.assertEqual(first.slug, "tyl-uonna-literatura")
        self.assertEqual(second.slug, "tyl-uonna-literatura-2")

    def test_menu_counts_only_published_materials_of_visible_rubrics(self) -> None:
        shown = Rubric.objects.create(name="Сонуннар")
        hidden = Rubric.objects.create(name="Без рубрики", show_in_menu=False)
        make_article("Раз", shown)
        make_article("Черновик", shown, is_published=False)
        make_article("Скрытая рубрика", hidden)
        cache.clear()
        menu = menu_rubrics()
        self.assertEqual([rubric.name for rubric in menu], ["Сонуннар"])
        self.assertEqual(menu[0].article_count, 1)

    def test_menu_is_refreshed_when_rubric_changes(self) -> None:
        rubric = Rubric.objects.create(name="Старое имя")
        self.assertEqual(menu_rubrics()[0].name, "Старое имя")
        rubric.name = "Новое имя"
        rubric.save()
        self.assertEqual(menu_rubrics()[0].name, "Новое имя")
        rubric.delete()
        self.assertEqual(menu_rubrics(), [])


class ImageTests(MediaTestCase):
    def _put(self, name: str, data: bytes) -> None:
        target = self.media_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def test_to_webp_shrinks_big_image(self) -> None:
        data, size = to_webp(BytesIO(jpeg_bytes(2400, 1200)))
        self.assertEqual(size, (settings.IMAGE_MAX_SIDE, 800))
        with Image.open(BytesIO(data)) as result:
            self.assertEqual(result.format, "WEBP")

    def test_to_webp_keeps_small_image_size_and_transparency(self) -> None:
        buffer = BytesIO()
        Image.new("RGBA", (40, 20), (255, 0, 0, 0)).save(buffer, "PNG")
        data, size = to_webp(BytesIO(buffer.getvalue()))
        self.assertEqual(size, (40, 20))
        with Image.open(BytesIO(data)) as result:
            self.assertEqual(result.mode, "RGBA")

    def test_thumb_is_created_once(self) -> None:
        self._put("wp/2024/foto.jpg", jpeg_bytes())
        url = thumb_url("wp/2024/foto.jpg", 480)
        target = self.media_dir / "thumbs/480/wp/2024/foto.webp"
        self.assertEqual(url, "/media/thumbs/480/wp/2024/foto.webp")
        with Image.open(target) as result:
            self.assertEqual(result.size, (480, 240))
        first_made = target.stat().st_mtime_ns
        self.assertEqual(thumb_url("wp/2024/foto.jpg", 480), url)
        self.assertEqual(target.stat().st_mtime_ns, first_made)

    def test_thumb_falls_back_to_original_when_source_is_missing_or_broken(self) -> None:
        self._put("wp/broken.jpg", b"not an image")
        self.assertEqual(thumb_url("wp/none.jpg", 480), "/media/wp/none.jpg")
        self.assertEqual(thumb_url("wp/broken.jpg", 480), "/media/wp/broken.jpg")
        self.assertEqual(thumb_url("", 480), "")

    def test_oversized_image_is_refused_instead_of_eating_memory(self) -> None:
        """«Бомба»: маленький файл с огромными размерами. Проверяем на уменьшенном пороге, чтобы не тратить память."""
        self._put("wp/bomb.jpg", jpeg_bytes(100, 100))
        for limit in (8_000, 1_000):  # 10 000 точек: сначала чуть больше порога, потом в десять раз больше
            with mock.patch.object(Image, "MAX_IMAGE_PIXELS", limit):
                with self.assertRaises((Image.DecompressionBombWarning, Image.DecompressionBombError)):
                    to_webp(BytesIO(jpeg_bytes(100, 100)))
                self.assertEqual(thumb_url("wp/bomb.jpg", 480), "/media/wp/bomb.jpg")
                self.assertIsNone(optimized_image(BytesIO(jpeg_bytes(100, 100)), "bomb.jpg"))

    def test_thumb_filter_accepts_empty_field(self) -> None:
        self.assertEqual(thumb(Article().cover, 480), "")

    def test_editor_upload_is_stored_as_webp_with_latin_name(self) -> None:
        name = EditorImageStorage().save("Фото 1.jpg", ContentFile(jpeg_bytes()))
        self.assertRegex(name, r"^editor/\d{4}/\d{2}/foto-1-[0-9a-f]{6}\.webp$")
        with Image.open(self.media_dir / name) as result:
            self.assertEqual(max(result.size), settings.IMAGE_MAX_SIDE)

    def test_upload_paths_are_latin_and_dated(self) -> None:
        today = dt.date.today()
        self.assertRegex(cover_path(None, "Мин обложкам.JPG"), rf"^covers/{today:%Y/%m}/min-oblozhkam-[0-9a-f]{{6}}\.jpg$")
        self.assertRegex(audio_path(None, "Кэпсээн №1.mp3"), rf"^audio/{today:%Y/%m}/kepseen-1-[0-9a-f]{{6}}\.mp3$")


class PageTests(MediaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.rubric = Rubric.objects.create(name="Сонуннар", description_ru="Новости", description_sah="Сонун")
        self.other = Rubric.objects.create(name="Хаппар")
        self.article = make_article("Саха тыла сайдар", self.rubric, body="<p>Олоҥхо туһунан кэпсээн</p>")

    def _fill(self, count: int) -> None:
        for number in range(count):
            make_article(f"Матырыйаал {number}", self.other)

    def test_home_shows_latest_material_and_rubrics(self) -> None:
        response = self.client.get("/")
        self.assertContains(response, "Саха тыла сайдар")
        self.assertContains(response, 'href="/rubrika/sonunnar/"')
        self.assertContains(response, "<h1")

    def test_home_works_with_empty_site(self) -> None:
        Article.objects.all().delete()
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_home_puts_materials_with_cover_first(self) -> None:
        upload = SimpleUploadedFile("a.jpg", jpeg_bytes(400, 300), content_type="image/jpeg")
        with_cover = make_article("С обложкой", self.rubric, cover=upload,
                                  published_at=timezone.now() - dt.timedelta(days=1))
        response = self.client.get("/")
        self.assertEqual(response.context["hero_prints"], [with_cover])
        self.assertIn(self.article, [response.context["side_article"], *response.context["wall"]])

    def test_list_is_paginated(self) -> None:
        self._fill(settings.ARTICLES_PER_PAGE)
        first = self.client.get("/materialy/")
        second = self.client.get("/materialy/?page=2")
        self.assertEqual(len(first.context["page"]), settings.ARTICLES_PER_PAGE)
        self.assertEqual(len(second.context["page"]), 1)
        self.assertContains(first, "?page=2")

    def test_wrong_page_number_is_not_found(self) -> None:
        for number in ("999", "abc", "0", "-1", "1.5", "²", "٣", ""):
            self.assertEqual(self.client.get("/materialy/", {"page": number}).status_code, 404, number)

    def test_canonical_address_keeps_page_number(self) -> None:
        self._fill(settings.ARTICLES_PER_PAGE)
        self.assertContains(self.client.get("/materialy/?page=2"), '/materialy/?page=2">')
        self.assertContains(self.client.get("/materialy/"), '/materialy/">')

    def test_morning_material_shows_local_date_not_utc(self) -> None:
        """00:30 по Якутску — это ещё вчерашний день по Гринвичу; на сайте должна стоять якутская дата."""
        local_time = timezone.make_aware(dt.datetime(2026, 3, 31, 0, 30))
        article = make_article("Утренний материал", self.rubric, published_at=local_time)
        response = self.client.get(article.get_absolute_url())
        self.assertContains(response, "31 марта 2026")
        self.assertNotContains(response, "30 марта 2026")

    def test_rubric_page_shows_only_its_materials(self) -> None:
        make_article("Чужой материал", self.other)
        response = self.client.get("/rubrika/sonunnar/")
        self.assertContains(response, "Саха тыла сайдар")
        self.assertNotContains(response, "Чужой материал")
        self.assertContains(response, "Новости")

    def test_unknown_rubric_is_not_found(self) -> None:
        self.assertEqual(self.client.get("/rubrika/net-takoy/").status_code, 404)

    def test_article_page_shows_text_and_related(self) -> None:
        neighbour = make_article("Сосед по рубрике", self.rubric)
        response = self.client.get(self.article.get_absolute_url())
        self.assertContains(response, "Олоҥхо туһунан кэпсээн")
        self.assertEqual(list(response.context["related"]), [neighbour])
        self.assertEqual(response.context["newer"], neighbour)
        self.assertIsNone(response.context["older"])

    def test_title_with_markup_is_escaped(self) -> None:
        article = make_article("<script>alert(1)</script>", self.rubric)
        response = self.client.get(article.get_absolute_url())
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_draft_is_hidden_from_visitors_but_visible_to_staff(self) -> None:
        draft = make_article("Черновик", self.rubric, is_published=False)
        self.assertEqual(self.client.get(draft.get_absolute_url()).status_code, 404)
        self.client.force_login(get_user_model().objects.create_user("editor", password="x", is_staff=True))
        response = self.client.get(draft.get_absolute_url())
        self.assertContains(response, 'content="noindex"')

    def test_video_article_has_player_that_loads_on_click_only(self) -> None:
        article = make_article("Видео", self.rubric, video_url=f"https://youtu.be/{YOUTUBE_ID}")
        response = self.client.get(article.get_absolute_url())
        self.assertContains(response, f'data-embed="https://www.youtube-nocookie.com/embed/{YOUTUBE_ID}')
        self.assertNotContains(response, "<iframe")

    def test_cover_is_not_repeated_when_it_is_already_in_text(self) -> None:
        upload = SimpleUploadedFile("a.jpg", jpeg_bytes(400, 300), content_type="image/jpeg")
        article = make_article("С фото", self.rubric, cover=upload)
        self.assertTrue(self.client.get(article.get_absolute_url()).context["show_cover"])
        article.body = f'<img src="{article.cover.url}">'
        article.save()
        self.assertFalse(self.client.get(article.get_absolute_url()).context["show_cover"])

    def test_search_ignores_case_of_cyrillic_and_sakha_letters(self) -> None:
        for query in ("САХА", "саха", "ОЛОҤХО", "олоҥхо туһунан", "  сайдар   тыла "):
            response = self.client.get("/poisk/", {"q": query})
            self.assertEqual(list(response.context["page"]), [self.article], query)

    def test_search_needs_every_word(self) -> None:
        response = self.client.get("/poisk/", {"q": "саха балык"})
        self.assertEqual(len(response.context["page"]), 0)

    def test_search_skips_drafts(self) -> None:
        make_article("Саха черновик", self.rubric, is_published=False)
        response = self.client.get("/poisk/", {"q": "черновик"})
        self.assertEqual(len(response.context["page"]), 0)

    def test_search_with_short_or_empty_query_shows_no_results(self) -> None:
        short = self.client.get("/poisk/", {"q": "с"})
        self.assertTrue(short.context["too_short"])
        self.assertIsNone(short.context["page"])
        empty = self.client.get("/poisk/")
        self.assertEqual(empty.status_code, 200)
        self.assertIsNone(empty.context["page"])

    def test_search_query_is_cut_and_escaped(self) -> None:
        response = self.client.get("/poisk/", {"q": '"><script>alert(1)</script>' + "я" * 200})
        self.assertLessEqual(len(response.context["query"]), settings.SEARCH_MAX_LENGTH)
        self.assertNotContains(response, "<script>alert(1)")

    def test_search_page_is_not_indexed(self) -> None:
        self.assertContains(self.client.get("/poisk/"), 'content="noindex, follow"')

    def test_feed_and_sitemap_list_published_materials(self) -> None:
        make_article("Тайный черновик", self.rubric, is_published=False)
        feed = self.client.get("/rss/")
        sitemap = self.client.get("/sitemap.xml")
        self.assertContains(feed, "Саха тыла сайдар")
        self.assertNotContains(feed, "Тайный черновик")
        self.assertContains(sitemap, self.article.get_absolute_url())
        self.assertContains(sitemap, "/rubrika/sonunnar/")
        self.assertNotContains(sitemap, "taynyy-chernovik")

    def test_pages_reject_post(self) -> None:
        for url in ("/", "/materialy/", "/poisk/", self.article.get_absolute_url()):
            self.assertEqual(self.client.post(url).status_code, 405, url)

    def test_pages_answer_head_requests(self) -> None:
        """HEAD-запросами проверяют сайт поисковики и службы наблюдения."""
        for url in ("/", "/materialy/", self.article.get_absolute_url()):
            self.assertEqual(self.client.head(url).status_code, 200, url)

    def test_rubric_description_follows_interface_language(self) -> None:
        self.client.get("/lang/sah/")
        self.assertContains(self.client.get("/rubrika/sonunnar/"), "Сонун.")


class AdminTests(MediaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser("boss", "", "parol-dlya-testa")
        self.client.force_login(self.admin)
        self.rubric = Rubric.objects.create(name="Сонуннар")
        self.article = make_article("Саха тыла", self.rubric)

    def test_lists_and_forms_open(self) -> None:
        for url in ("/admin/", "/admin/articles/article/", "/admin/articles/article/add/",
                    f"/admin/articles/article/{self.article.pk}/change/", "/admin/articles/rubric/",
                    "/admin/core/uistring/", "/admin/core/sitesettings/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_search_in_admin_ignores_cyrillic_case(self) -> None:
        make_article("Другое", self.rubric)
        response = self.client.get("/admin/articles/article/", {"q": "САХА"})
        self.assertEqual([item.pk for item in response.context["cl"].result_list], [self.article.pk])

    def test_material_can_be_created_through_admin_form(self) -> None:
        response = self.client.post("/admin/articles/article/add/", {
            "title": "Саҥа ыстатыйа", "rubrics": [self.rubric.pk], "body": "<p>Текст</p><script>x</script>",
            "cover_alt": "", "video_url": "", "author_name": "", "lead": "", "slug": "",
            "is_published": "on", "published_at_0": "15.11.2026", "published_at_1": "12:00:00",
        })
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["errors"])
        created = Article.objects.get(title="Саҥа ыстатыйа")
        self.assertEqual(created.slug, "sanga-ystatyya")
        self.assertEqual(created.body, "<p>Текст</p>")
        self.assertEqual(list(created.rubrics.all()), [self.rubric])

    def test_publish_and_unpublish_actions(self) -> None:
        data = {"action": "unpublish", "_selected_action": [self.article.pk]}
        self.client.post("/admin/articles/article/", data)
        self.assertFalse(Article.objects.get(pk=self.article.pk).is_published)
        self.client.post("/admin/articles/article/", {**data, "action": "publish"})
        self.assertTrue(Article.objects.get(pk=self.article.pk).is_published)

    def test_bulk_actions_refresh_menu_counter_and_change_time(self) -> None:
        self.assertEqual(menu_rubrics()[0].article_count, 1)
        before = Article.objects.get(pk=self.article.pk).updated_at
        self.client.post("/admin/articles/article/", {"action": "unpublish", "_selected_action": [self.article.pk]})
        self.assertEqual(menu_rubrics()[0].article_count, 0)
        self.assertGreater(Article.objects.get(pk=self.article.pk).updated_at, before)

    def test_rubrics_cannot_be_deleted_in_bulk(self) -> None:
        response = self.client.get("/admin/articles/rubric/")
        self.assertIsNone(response.context["action_form"])  # у списка рубрик нет действий «для выбранных»
        self.client.post("/admin/articles/rubric/", {"action": "delete_selected", "_selected_action": [self.rubric.pk],
                                                     "post": "yes"})
        self.assertTrue(Rubric.objects.filter(pk=self.rubric.pk).exists())

    def test_rubric_with_materials_cannot_be_deleted(self) -> None:
        request = RequestFactory().get("/admin/articles/rubric/")
        request.user = self.admin
        rubric_admin = RubricAdmin(Rubric, admin_site)
        self.assertFalse(rubric_admin.has_delete_permission(request, self.rubric))
        self.assertTrue(rubric_admin.has_delete_permission(request, Rubric.objects.create(name="Пустая")))

    def test_editor_image_upload_needs_staff(self) -> None:
        upload = {"upload": SimpleUploadedFile("a.jpg", jpeg_bytes(300, 200), content_type="image/jpeg")}
        allowed = self.client.post("/ckeditor5/image_upload/", upload)
        self.assertEqual(allowed.status_code, 200)
        self.assertRegex(allowed.json()["url"], r"^/media/editor/\d{4}/\d{2}/a-[0-9a-f]{6}\.webp$")
        self.client.logout()
        upload = {"upload": SimpleUploadedFile("a.jpg", jpeg_bytes(300, 200), content_type="image/jpeg")}
        self.assertNotEqual(self.client.post("/ckeditor5/image_upload/", upload).status_code, 200)

    def test_editor_upload_works_with_token_from_form_and_fails_without_it(self) -> None:
        """CSRF-cookie закрыт от скриптов, поэтому редактор берёт токен из скрытого поля формы."""
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.admin)
        page = strict.get("/admin/articles/article/add/").content.decode()
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page).group(1)
        self.assertTrue(strict.cookies[settings.CSRF_COOKIE_NAME]["httponly"])

        def upload(**headers):
            image = SimpleUploadedFile("a.jpg", jpeg_bytes(300, 200), content_type="image/jpeg")
            return strict.post("/ckeditor5/image_upload/", {"upload": image}, **headers)

        self.assertEqual(upload(HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertEqual(upload().status_code, 403)

    def test_editor_refuses_file_that_is_not_an_image(self) -> None:
        response = self.client.post("/ckeditor5/image_upload/", {"upload": SimpleUploadedFile("a.jpg", b"<?php ?>")})
        self.assertEqual(response.status_code, 400)

    def test_admin_requires_login(self) -> None:
        self.client.logout()
        self.assertEqual(self.client.get("/admin/articles/article/").status_code, 302)


class WordPressImportTests(MediaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.export_dir = Path(tempfile.mkdtemp(prefix="talban-test-export-"))
        self.addCleanup(shutil.rmtree, self.export_dir, ignore_errors=True)
        folder = self.export_dir / "media/2024/01"
        folder.mkdir(parents=True)
        (folder / "Фото один.jpg").write_bytes(jpeg_bytes())
        (folder / "запись.mp3").write_bytes(b"ID3-fake-audio")
        (folder / "ролик.mp4").write_bytes(b"fake-video")
        (folder / "битая.jpg").write_bytes(b"not an image")
        (self.export_dir.parent / "secret.txt").write_text("секрет", encoding="utf-8")
        self.addCleanup((self.export_dir.parent / "secret.txt").unlink, missing_ok=True)

    def _post(self, post_id: int, title: str, html: str, **extra) -> dict:
        post = {"id": post_id, "slug": f"post-{post_id}", "title": title, "date": "2024-01-15T10:00:00",
                "modified": "2024-01-16T10:00:00", "categories": [{"id": 5, "name": "Хаппар", "slug": "x"}],
                "tags": [], "excerpt": "", "featured_image": None, "content_markdown": "", "content_html": html,
                "attachments": []}
        return {**post, **extra}

    def _run(self, posts: list[dict], limit: int | None = None):
        (self.export_dir / "posts.json").write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
        return PostImporter(self.export_dir).run(limit=limit)

    def test_plain_post_becomes_article_with_cover_and_rubric(self) -> None:
        featured = {"path": "media/2024/01/Фото один.jpg", "alt": "Дети читают книгу", "caption": ""}
        report = self._run([self._post(10, "Саха тыла", "<p>Текст</p>", featured_image=featured, excerpt="Кратко")])
        article = Article.objects.get(legacy_id=10)
        self.assertEqual((report.created, report.updated), (1, 0))
        self.assertEqual(article.title, "Саха тыла")
        self.assertEqual(article.lead, "Кратко")
        self.assertEqual([rubric.legacy_id for rubric in article.rubrics.all()], [5])
        self.assertRegex(article.cover.name, r"^wp/2024/01/foto-odin-[0-9a-f]{8}\.webp$")
        self.assertEqual((article.cover_width, article.cover_height), (settings.IMAGE_MAX_SIDE, 800))
        self.assertEqual(article.cover_alt, "Дети читают книгу")
        self.assertTrue((self.media_dir / article.cover.name).is_file())
        self.assertEqual(timezone.localtime(article.published_at).strftime("%Y-%m-%d %H:%M"), "2024-01-15 10:00")

    def test_filename_like_alt_is_dropped(self) -> None:
        featured = {"path": "media/2024/01/Фото один.jpg", "alt": "Без-имени-1", "caption": ""}
        self._run([self._post(11, "Саха", "<p>Текст</p>", featured_image=featured)])
        self.assertEqual(Article.objects.get(legacy_id=11).cover_alt, "")

    def test_image_in_text_gets_new_address_and_size(self) -> None:
        html = '<figure><img alt="Фото" height="1" src="media/2024/01/Фото один.jpg" width="1"/></figure>'
        self._run([self._post(12, "С фото", html)])
        body = Article.objects.get(legacy_id=12).body
        self.assertRegex(body, r'src="/media/wp/2024/01/foto-odin-[0-9a-f]{8}\.webp"')
        self.assertIn(f'width="{settings.IMAGE_MAX_SIDE}"', body)
        self.assertIn('height="800"', body)
        self.assertNotIn("Фото один.jpg", body)
        self.assertTrue(body.startswith('<figure class="image"><img'), body[:60])

    def test_audio_is_copied_and_marks_article_as_audio(self) -> None:
        self._run([self._post(13, "Аудио", '<figure><audio controls="" src="media/2024/01/запись.mp3"></audio></figure>')])
        article = Article.objects.get(legacy_id=13)
        self.assertEqual(article.kind, "audio")
        self.assertRegex(article.body, r'src="/media/wp/2024/01/zapis-[0-9a-f]{8}\.mp3"')
        self.assertEqual(len(list((self.media_dir / "wp/2024/01").glob("zapis-*.mp3"))), 1)

    def test_video_post_with_link_as_title_gets_real_title_and_player(self) -> None:
        self._run([self._post(14, f"https://youtu.be/{YOUTUBE_ID}", "<p>Сахалыы сурук-бичик</p>")])
        article = Article.objects.get(legacy_id=14)
        self.assertEqual(article.title, "Сахалыы сурук-бичик")
        self.assertEqual(article.video_url, f"https://youtu.be/{YOUTUBE_ID}")
        self.assertEqual((article.kind, article.body), ("video", ""))
        self.assertEqual(article.slug, "sakhalyy-suruk-bichik")

    def test_bare_video_link_in_text_becomes_player(self) -> None:
        html = (f"<p>Текст</p><figure><div> https://youtu.be/{YOUTUBE_ID} </div></figure>"
                "<figure><div> https://www.youtube.com/embed/9uwkzwaWzB4 </div></figure>")
        self._run([self._post(15, "С видео", html)])
        article = Article.objects.get(legacy_id=15)
        self.assertEqual(article.video_url, f"https://youtu.be/{YOUTUBE_ID}")
        self.assertNotIn(YOUTUBE_ID, article.body)
        self.assertIn('<a href="https://www.youtube.com/embed/9uwkzwaWzB4"', article.body)

    def test_video_file_inserted_as_image_becomes_player(self) -> None:
        self._run([self._post(16, "Ролик", '<figure><img alt="" src="media/2024/01/ролик.mp4"/></figure>')])
        self.assertRegex(Article.objects.get(legacy_id=16).body, r'<video controls="" src="/media/wp/2024/01/rolik-[0-9a-f]{8}\.mp4"')

    def test_foreign_and_broken_images_are_dropped(self) -> None:
        html = ('<figure><img src="https://example.com/x.jpg"/></figure>'
                '<figure><img src="media/2024/01/битая.jpg"/></figure><p>Текст</p>')
        report = self._run([self._post(17, "Чистка", html)])
        self.assertEqual(Article.objects.get(legacy_id=17).body, "<p>Текст</p>")
        self.assertEqual(report.bad_images, ["media/2024/01/битая.jpg"])

    def test_links_to_old_site_point_to_new_home(self) -> None:
        self._run([self._post(18, "Ссылка", '<p><a href="https://sakhaetigentyla.ru/">сайт</a></p>')])
        self.assertIn('<a href="/"', Article.objects.get(legacy_id=18).body)

    def test_missing_file_and_path_outside_export_are_reported_not_copied(self) -> None:
        html = '<p><a href="media/2024/01/нет.pdf">файл</a> <a href="media/../../secret.txt">секрет</a></p>'
        report = self._run([self._post(19, "Нет файла", html)])
        self.assertEqual(sorted(report.missing_files), ["media/../../secret.txt", "media/2024/01/нет.pdf"])
        copied = [path.name for path in self.media_dir.rglob("*") if path.is_file()]
        self.assertFalse([name for name in copied if "secret" in name])
        self.assertIn('href="#"', Article.objects.get(legacy_id=19).body)

    def test_text_before_first_tag_is_wrapped_in_paragraph(self) -> None:
        self._run([self._post(20, "Старая запись", "Вступление без тега\n<ol><li>Пункт</li></ol>")])
        self.assertTrue(Article.objects.get(legacy_id=20).body.startswith("<p>Вступление без тега</p>"))

    def test_second_run_keeps_editor_changes_and_adds_only_new_posts(self) -> None:
        posts = [self._post(21, "Раз", "<p>Текст</p>"), self._post(22, "Два", "<p>Текст</p>")]
        self._run(posts)
        edited = Article.objects.get(legacy_id=21)
        edited.title, edited.is_published = "Исправлено редактором", False
        edited.save()
        report = self._run([*posts, self._post(24, "Три", "<p>Текст</p>")])
        self.assertEqual((report.created, report.updated, report.kept), (1, 0, 2))
        self.assertEqual(Article.objects.count(), 3)
        kept = Article.objects.get(legacy_id=21)
        self.assertEqual((kept.title, kept.is_published), ("Исправлено редактором", False))

    def test_forced_update_rewrites_text_but_not_publication_status(self) -> None:
        posts = [self._post(21, "Раз", "<p>Текст</p>"), self._post(22, "Два", "<p>Текст</p>")]
        self._run(posts)
        slug = Article.objects.get(legacy_id=21).slug
        Article.objects.filter(legacy_id=22).update(is_published=False)
        changed = [{**posts[0], "content_html": "<p>Новый текст</p>"}, posts[1]]
        (self.export_dir / "posts.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        report = PostImporter(self.export_dir, update_existing=True).run()
        self.assertEqual((report.created, report.updated, report.kept), (0, 2, 0))
        self.assertEqual(Article.objects.count(), 2)
        self.assertEqual(Article.objects.get(legacy_id=21).body, "<p>Новый текст</p>")
        self.assertEqual(Article.objects.get(legacy_id=21).slug, slug)
        self.assertFalse(Article.objects.get(legacy_id=22).is_published)

    def test_files_that_browser_could_run_are_not_copied(self) -> None:
        folder = self.export_dir / "media/2024/01"
        (folder / "page.html").write_text("<script>alert(1)</script>", encoding="utf-8")
        (folder / "risunok.svg").write_text("<svg onload='alert(1)'/>", encoding="utf-8")
        html = '<p><a href="media/2024/01/page.html">страница</a> <a href="media/2024/01/risunok.svg">рисунок</a></p>'
        report = self._run([self._post(25, "Опасные файлы", html)])
        self.assertEqual(sorted(report.skipped_files), ["media/2024/01/page.html", "media/2024/01/risunok.svg"])
        copied = {path.suffix for path in self.media_dir.rglob("*") if path.is_file()}
        self.assertFalse(copied & {".html", ".svg"})
        self.assertNotIn("page", Article.objects.get(legacy_id=25).body)

    def test_gif_image_is_converted_like_other_images(self) -> None:
        buffer = BytesIO()
        Image.new("P", (60, 40)).save(buffer, "GIF")
        (self.export_dir / "media/2024/01/anim.gif").write_bytes(buffer.getvalue())
        self._run([self._post(26, "Гифка", '<figure><img src="media/2024/01/anim.gif"/></figure>')])
        self.assertRegex(Article.objects.get(legacy_id=26).body, r'src="/media/wp/2024/01/anim-[0-9a-f]{8}\.webp"')

    def test_post_without_known_category_goes_to_fallback_rubric(self) -> None:
        self._run([self._post(23, "Без рубрики", "<p>Текст</p>", categories=[{"id": 999, "name": "?", "slug": "?"}])])
        self.assertEqual([rubric.legacy_id for rubric in Article.objects.get(legacy_id=23).rubrics.all()], [1])

    def test_limit_imports_only_first_posts(self) -> None:
        report = self._run([self._post(number, f"Запись {number}", "<p>Текст</p>") for number in (30, 31, 32)], limit=2)
        self.assertEqual(report.created, 2)
        self.assertEqual(Article.objects.count(), 2)

    def test_command_runs_and_requires_posts_file(self) -> None:
        self._run([self._post(40, "Команда", "<p>Текст</p>")])
        Article.objects.all().delete()
        output = StringIO()
        call_command("import_wp", str(self.export_dir), stdout=output)
        self.assertEqual(Article.objects.count(), 1)
        self.assertIn("создано: 1", output.getvalue())
        again = StringIO()
        call_command("import_wp", str(self.export_dir), stdout=again)
        self.assertIn("оставлено без изменений: 1", again.getvalue())
        forced = StringIO()
        call_command("import_wp", str(self.export_dir), "--update", stdout=forced)
        self.assertIn("обновлено: 1", forced.getvalue())
        with self.assertRaises(CommandError):
            call_command("import_wp", str(self.export_dir / "media"))

    def test_warm_thumbs_prepares_cover_thumbnails_once(self) -> None:
        featured = {"path": "media/2024/01/Фото один.jpg", "alt": "", "caption": ""}
        self._run([self._post(41, "С обложкой", "<p>Текст</p>", featured_image=featured)])
        output = StringIO()
        call_command("warm_thumbs", stdout=output)
        self.assertIn("готово: 2", output.getvalue())
        made = sorted(path.parent.parent.parent.parent.name for path in (self.media_dir / "thumbs").rglob("*.webp"))
        self.assertEqual(made, ["480", "960"])
        self.assertFalse(list(self.media_dir.rglob("*.tmp")))
