"""Тесты общей части сайта: текст, языки интерфейса, очистка HTML, служебные страницы, команда setup."""
import datetime as dt
import re
import shutil
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from articles.models import Rubric
from core import i18n
from core.html import clean_html
from core.models import SINGLETON_ID, SiteSettings, UiString
from core.security import admins_with_default_password, assert_admin_password_changed
from core.text import plain_text, reading_minutes, shorten, translit_slug
from core.ui_strings import UI_STRINGS

TEMPLATES_DIR = Path(settings.BASE_DIR) / "templates"


class TextTests(SimpleTestCase):
    def test_translit_slug_converts_russian_and_sakha_letters(self) -> None:
        self.assertEqual(translit_slug("Саха тыла"), "sakha-tyla")
        self.assertEqual(translit_slug("Олоҥхо өйдөбүлэ: һ, ү, ҕ"), "olongkho-oydobule-h-u-gh")

    def test_translit_slug_keeps_only_safe_characters(self) -> None:
        slug = translit_slug("«Тыл» — омук тыына! №1 (2024)")
        self.assertRegex(slug, r"^[a-z0-9]+(-[a-z0-9]+)*$")

    def test_translit_slug_cuts_to_max_length_without_trailing_dash(self) -> None:
        slug = translit_slug("слово " * 30, max_length=20)
        self.assertLessEqual(len(slug), 20)
        self.assertFalse(slug.endswith("-"))

    def test_translit_slug_falls_back_for_text_without_letters(self) -> None:
        self.assertEqual(translit_slug("…!?"), "material")

    def test_plain_text_strips_tags_and_decodes_entities(self) -> None:
        self.assertEqual(plain_text("<p>Саха&nbsp;тыла</p><p>уонна <b>литература</b> &amp; тыл</p>"),
                         "Саха тыла уонна литература & тыл")

    def test_shorten_keeps_short_text(self) -> None:
        self.assertEqual(shorten("Кылгас", 20), "Кылгас")

    def test_shorten_cuts_on_word_boundary_with_ellipsis(self) -> None:
        result = shorten("Саха тыла уонна литература", 12)
        self.assertEqual(result, "Саха тыла…")

    def test_reading_minutes_is_at_least_one(self) -> None:
        self.assertEqual(reading_minutes(""), 1)
        self.assertEqual(reading_minutes("слово " * 480), 3)


class I18nTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_normalize_lang_falls_back_to_russian(self) -> None:
        self.assertEqual(i18n.normalize_lang("sah"), "sah")
        self.assertEqual(i18n.normalize_lang("en"), "ru")
        self.assertEqual(i18n.normalize_lang(None), "ru")

    def test_translate_returns_both_languages(self) -> None:
        self.assertEqual(i18n.translate("nav.search", "ru"), "Поиск")
        self.assertEqual(i18n.translate("nav.search", "sah"), "Көрдөөһүн")

    def test_translate_returns_unknown_key_as_is(self) -> None:
        self.assertEqual(i18n.translate("no.such.key", "ru"), "no.such.key")

    def test_admin_edit_overrides_default_string(self) -> None:
        UiString.objects.create(key="nav.search", ru="Найти", sah="Бул")
        self.assertEqual(i18n.translate("nav.search", "ru"), "Найти")
        self.assertEqual(i18n.translate("nav.search", "sah"), "Бул")

    def test_empty_admin_value_falls_back_to_default(self) -> None:
        UiString.objects.create(key="nav.search", ru="Найти", sah="")
        self.assertEqual(i18n.translate("nav.search", "sah"), "Көрдөөһүн")

    def test_deleting_admin_string_restores_default(self) -> None:
        row = UiString.objects.create(key="nav.search", ru="Найти", sah="Бул")
        self.assertEqual(i18n.translate("nav.search", "ru"), "Найти")
        row.delete()
        self.assertEqual(i18n.translate("nav.search", "ru"), "Поиск")

    def test_plural_form_follows_russian_rules(self) -> None:
        expected = {1: "one", 2: "few", 4: "few", 5: "many", 11: "many", 12: "many",
                    21: "one", 22: "few", 25: "many", 111: "many", 0: "many"}
        for number, form in expected.items():
            self.assertEqual(i18n.plural_form(number), form, number)

    def test_count_label_declines_in_russian_and_not_in_sakha(self) -> None:
        self.assertEqual(i18n.count_label(1, "count.materials", "ru"), "1 материал")
        self.assertEqual(i18n.count_label(3, "count.materials", "ru"), "3 материала")
        self.assertEqual(i18n.count_label(417, "count.materials", "ru"), "417 материалов")
        self.assertEqual(i18n.count_label(417, "count.materials", "sah"), "417 матырыйаал")

    def test_format_date_in_both_languages(self) -> None:
        day = dt.date(2026, 5, 4)
        self.assertEqual(i18n.format_date(day, "ru"), "4 мая 2026")
        self.assertEqual(i18n.format_date(day, "sah"), "2026 с. ыам ыйын 4 күнэ")

    def test_every_default_string_has_both_languages(self) -> None:
        for key, (ru, sah) in UI_STRINGS.items():
            self.assertTrue(ru.strip() and sah.strip(), key)


class CleanHtmlTests(SimpleTestCase):
    def test_removes_script_with_its_content(self) -> None:
        self.assertEqual(clean_html("<p>Текст</p><script>alert(1)</script>"), "<p>Текст</p>")

    def test_removes_iframe_and_event_handlers(self) -> None:
        cleaned = clean_html('<p onclick="x()">Текст</p><iframe src="https://evil.example"></iframe>')
        self.assertEqual(cleaned, "<p>Текст</p>")

    def test_removes_javascript_links(self) -> None:
        cleaned = clean_html('<a href="javascript:alert(1)">ссылка</a>')
        self.assertNotIn("javascript", cleaned)

    def test_external_image_is_removed_completely(self) -> None:
        cleaned = clean_html('<figure><img src="https://example.com/a.jpg" onerror="x()"></figure><p>Текст</p>')
        self.assertEqual(cleaned, "<p>Текст</p>")

    def test_local_image_is_kept_and_made_lazy(self) -> None:
        cleaned = clean_html('<img src="/media/wp/a.webp" alt="Фото" width="10" height="5">')
        self.assertIn('src="/media/wp/a.webp"', cleaned)
        self.assertIn('loading="lazy"', cleaned)
        self.assertIn('alt="Фото"', cleaned)

    def test_local_path_with_parent_folder_is_rejected(self) -> None:
        escapes = ("/media/../secret.png", "/media/%2e%2e/admin/", "/media/%2E%2E%2Fadmin/", "/media/a.png?next=/admin/",
                   "/media/a b.png", "/media\\..\\admin", "/mediafake/a.png", "//evil.example/media/a.png")
        for source in escapes:
            self.assertNotIn("<img", clean_html(f'<img src="{source}">'), source)

    def test_audio_from_another_site_is_removed(self) -> None:
        cleaned = clean_html('<figure><audio controls src="blob:https://old.example/1"></audio></figure>')
        self.assertEqual(cleaned, "")

    def test_local_audio_is_kept(self) -> None:
        cleaned = clean_html('<audio controls src="/media/wp/a.mp3"></audio>')
        self.assertIn('src="/media/wp/a.mp3"', cleaned)
        self.assertIn('preload="none"', cleaned)

    def test_top_heading_is_demoted(self) -> None:
        self.assertEqual(clean_html("<h1>Заголовок</h1>"), "<h2>Заголовок</h2>")

    def test_empty_blocks_are_removed(self) -> None:
        self.assertEqual(clean_html("<p></p><p>&nbsp;</p><div><p> </p></div><p>Текст</p>"), "<p>Текст</p>")

    def test_links_get_safe_rel(self) -> None:
        self.assertIn('rel="noopener noreferrer"', clean_html('<a href="https://sah.wikipedia.org">вики</a>'))

    def test_editor_classes_survive_and_other_classes_do_not(self) -> None:
        cleaned = clean_html('<figure class="image evil"><img src="/media/a.webp"></figure><p class="x">т</p>')
        self.assertIn('<figure class="image">', cleaned)
        self.assertIn("<p>т</p>", cleaned)

    def test_none_and_empty_give_empty_string(self) -> None:
        self.assertEqual(clean_html(""), "")
        self.assertEqual(clean_html(None), "")


class SiteSettingsTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_load_creates_single_record(self) -> None:
        first = SiteSettings.load()
        cache.clear()
        second = SiteSettings.load()
        self.assertEqual(first.pk, SINGLETON_ID)
        self.assertEqual(second.pk, SINGLETON_ID)
        self.assertEqual(SiteSettings.objects.count(), 1)

    def test_saving_new_instance_never_creates_second_record(self) -> None:
        SiteSettings.load()
        SiteSettings(site_name="Другой").save()
        self.assertEqual(SiteSettings.objects.count(), 1)
        self.assertEqual(SiteSettings.objects.get().site_name, "Другой")

    def test_save_cleans_about_html_and_refreshes_cache(self) -> None:
        site = SiteSettings.load()
        site.about_ru = "<p>О нас</p><script>alert(1)</script>"
        site.save()
        self.assertEqual(SiteSettings.load().about_ru, "<p>О нас</p>")

    def test_language_helpers_pick_language(self) -> None:
        site = SiteSettings(tagline_ru="Девиз", tagline_sah="Дэбиис", intro_ru="Вступление", intro_sah="Киирии",
                            about_ru="<p>ру</p>", about_sah="<p>сах</p>")
        self.assertEqual(site.tagline("sah"), "Дэбиис")
        self.assertEqual(site.tagline("ru"), "Девиз")
        self.assertEqual(site.intro("sah"), "Киирии")
        self.assertEqual(site.about("sah"), "<p>сах</p>")

    def test_empty_sakha_about_falls_back_to_russian(self) -> None:
        site = SiteSettings(about_ru="<p>ру</p>", about_sah="")
        self.assertEqual(site.about("sah"), "<p>ру</p>")


class PageTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_about_and_privacy_pages_open(self) -> None:
        for url in ("/o-sayte/", "/konfidentsialnost/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_privacy_page_is_in_russian_even_in_sakha_interface(self) -> None:
        self.client.cookies[i18n.LANG_COOKIE] = "sah"
        response = self.client.get("/konfidentsialnost/")
        self.assertContains(response, "не собирает персональные данные")

    def test_pages_reject_post(self) -> None:
        self.assertEqual(self.client.post("/o-sayte/").status_code, 405)

    def test_set_language_stores_cookie_and_returns_to_page(self) -> None:
        response = self.client.get("/lang/sah/?next=/o-sayte/")
        self.assertRedirects(response, "/o-sayte/", fetch_redirect_response=False)
        self.assertEqual(response.cookies[i18n.LANG_COOKIE].value, "sah")
        self.assertTrue(response.cookies[i18n.LANG_COOKIE]["httponly"])

    def test_set_language_rejects_external_next_url(self) -> None:
        for target in ("https://evil.example/", "//evil.example/", "javascript:alert(1)"):
            response = self.client.get("/lang/sah/", {"next": target})
            self.assertRedirects(response, "/", fetch_redirect_response=False, msg_prefix=target)

    def test_unknown_language_code_becomes_russian(self) -> None:
        response = self.client.get("/lang/xx/")
        self.assertEqual(response.cookies[i18n.LANG_COOKIE].value, "ru")

    def test_interface_switches_to_sakha(self) -> None:
        self.client.get("/lang/sah/")
        response = self.client.get("/o-sayte/")
        self.assertContains(response, '<html lang="sah">')
        self.assertContains(response, UI_STRINGS["nav.search"][1])

    def test_interface_is_russian_by_default_and_with_bad_cookie(self) -> None:
        self.client.cookies[i18n.LANG_COOKIE] = "<script>"
        response = self.client.get("/o-sayte/")
        self.assertContains(response, '<html lang="ru">')
        self.assertContains(response, UI_STRINGS["nav.search"][0])

    def test_robots_txt_hides_admin_and_points_to_sitemap(self) -> None:
        response = self.client.get("/robots.txt")
        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        self.assertContains(response, "Disallow: /admin/")
        self.assertContains(response, "/sitemap.xml")

    def test_unknown_address_shows_own_404_page(self) -> None:
        response = self.client.get("/takoy-stranitsy-net/")
        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "404.html")
        self.assertContains(response, UI_STRINGS["e404.title"][0], status_code=404)

    def test_owner_line_and_email_appear_only_when_filled(self) -> None:
        self.assertNotContains(self.client.get("/konfidentsialnost/"), "Владелец сайта")
        site = SiteSettings.load()
        site.owner_line = "ИП Тестовая А. А., ИНН 000000000000"
        site.email = "red@example.com"
        site.save()
        response = self.client.get("/konfidentsialnost/")
        self.assertContains(response, "ИП Тестовая А. А.")
        self.assertContains(response, "mailto:red@example.com")


class SecurityHeaderTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_public_page_has_csp_with_nonce(self) -> None:
        response = self.client.get("/o-sayte/")
        policy = response["Content-Security-Policy"]
        nonce = re.search(r"'nonce-([^']+)'", policy).group(1)
        self.assertIn("default-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertContains(response, f'nonce="{nonce}"')

    def test_nonce_differs_between_requests(self) -> None:
        first = self.client.get("/o-sayte/")["Content-Security-Policy"]
        second = self.client.get("/o-sayte/")["Content-Security-Policy"]
        self.assertNotEqual(first, second)

    def test_public_page_has_permissions_policy_and_frame_ban(self) -> None:
        response = self.client.get("/o-sayte/")
        self.assertIn("camera=()", response["Permissions-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_admin_keeps_its_own_scripts(self) -> None:
        response = self.client.get("/admin/login/")
        self.assertNotIn("Content-Security-Policy", response)

    def test_page_templates_have_no_inline_styles_or_handlers(self) -> None:
        """Строгая политика CSP запрещает style="…" и onclick="…" — в шаблонах их быть не должно."""
        for template in TEMPLATES_DIR.rglob("*.html"):
            source = template.read_text(encoding="utf-8")
            self.assertNotRegex(source, r"\sstyle=\"", template.name)
            self.assertNotRegex(source, r"\son[a-z]+=\"", template.name)


class LoginThrottleTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        get_user_model().objects.create_superuser("boss", "", "vernyy-parol-123")

    def _try(self, password: str, **headers):
        return self.client.post("/admin/login/", {"username": "boss", "password": password}, **headers)

    @override_settings(LOGIN_ATTEMPT_LIMIT=3)
    def test_login_is_paused_after_too_many_failures(self) -> None:
        for _attempt in range(3):
            self.assertEqual(self._try("ne-tot").status_code, 200)
        blocked = self._try("vernyy-parol-123")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("Слишком много", blocked.content.decode())

    @override_settings(LOGIN_ATTEMPT_LIMIT=3)
    def test_successful_logins_are_not_counted(self) -> None:
        for _attempt in range(5):
            self.assertEqual(self._try("vernyy-parol-123").status_code, 302)
            self.client.logout()

    @override_settings(LOGIN_ATTEMPT_LIMIT=2)
    def test_login_form_itself_stays_open(self) -> None:
        for _attempt in range(2):
            self._try("ne-tot")
        self.assertEqual(self.client.get("/admin/login/").status_code, 200)

    @override_settings(LOGIN_ATTEMPT_LIMIT=2, BEHIND_PROXY=True)
    def test_behind_proxy_visitors_are_counted_separately(self) -> None:
        for _attempt in range(2):
            self._try("ne-tot", HTTP_X_FORWARDED_FOR="203.0.113.5")
        self.assertEqual(self._try("ne-tot", HTTP_X_FORWARDED_FOR="203.0.113.5").status_code, 429)
        self.assertEqual(self._try("ne-tot", HTTP_X_FORWARDED_FOR="198.51.100.7").status_code, 200)

    @override_settings(LOGIN_ATTEMPT_LIMIT=2, BEHIND_PROXY=True)
    def test_forged_first_address_does_not_reset_counter(self) -> None:
        """Посетитель может дописать что угодно в начало X-Forwarded-For — верим только адресу от Caddy (последнему)."""
        for number in range(2):
            self._try("ne-tot", HTTP_X_FORWARDED_FOR=f"10.0.0.{number}, 203.0.113.5")
        self.assertEqual(self._try("ne-tot", HTTP_X_FORWARDED_FOR="10.9.9.9, 203.0.113.5").status_code, 429)

    @override_settings(LOGIN_ATTEMPT_LIMIT=2, BEHIND_PROXY=True)
    def test_ipv6_subscriber_network_counts_as_one_visitor(self) -> None:
        """У IPv6-абонента миллиарды адресов в своей сети /64 — менять их, чтобы обойти счётчик, бесполезно."""
        for tail in ("1", "2"):
            self._try("ne-tot", HTTP_X_FORWARDED_FOR=f"2001:db8:1:2::{tail}")
        self.assertEqual(self._try("ne-tot", HTTP_X_FORWARDED_FOR="2001:db8:1:2:aaaa::9").status_code, 429)
        self.assertEqual(self._try("ne-tot", HTTP_X_FORWARDED_FOR="2001:db8:1:3::1").status_code, 200)

    @override_settings(LOGIN_ATTEMPT_LIMIT=2, LOGIN_ATTEMPT_WINDOW=900)
    def test_pause_lasts_full_window_on_file_cache_used_on_server(self) -> None:
        """У файлового кэша incr() молча сокращал паузу до 5 минут — проверяем срок на нём самом."""
        cache_dir = tempfile.mkdtemp(prefix="talban-test-cache-")
        self.addCleanup(shutil.rmtree, cache_dir, ignore_errors=True)
        file_cache = {"default": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                                  "LOCATION": cache_dir}}
        with override_settings(CACHES=file_cache):
            with mock.patch("django.core.cache.backends.filebased.time.time", return_value=1_000_000.0):
                for _attempt in range(3):
                    self._try("ne-tot")
            with mock.patch("django.core.cache.backends.filebased.time.time", return_value=1_000_000.0 + 600):
                self.assertEqual(self._try("ne-tot").status_code, 429)
            with mock.patch("django.core.cache.backends.filebased.time.time", return_value=1_000_000.0 + 3000):
                self.assertEqual(self._try("ne-tot").status_code, 200)


class DefaultPasswordGuardTests(TestCase):
    def test_server_refuses_to_start_with_default_password(self) -> None:
        get_user_model().objects.create_superuser("admin", "", settings.DEFAULT_ADMIN_PASSWORD)
        self.assertEqual(admins_with_default_password(), ["admin"])
        with override_settings(DEBUG=False):
            with self.assertRaisesMessage(ImproperlyConfigured, "changepassword admin"):
                assert_admin_password_changed()

    def test_own_password_and_debug_mode_pass(self) -> None:
        get_user_model().objects.create_superuser("admin", "", "svoy-dlinnyy-parol")
        with override_settings(DEBUG=False):
            assert_admin_password_changed()
        get_user_model().objects.create_user("editor", password=settings.DEFAULT_ADMIN_PASSWORD, is_staff=True)
        with override_settings(DEBUG=True):
            assert_admin_password_changed()
        with override_settings(DEBUG=False):
            with self.assertRaises(ImproperlyConfigured):
                assert_admin_password_changed()


class AddEditorCommandTests(TestCase):
    def test_editor_gets_group_and_random_password(self) -> None:
        call_command("setup", stdout=StringIO())
        output = StringIO()
        call_command("add_editor", "angelina", stdout=output)
        editor = get_user_model().objects.get(username="angelina")
        password = output.getvalue().strip().rsplit(" ", 1)[-1]
        self.assertTrue(editor.is_staff)
        self.assertFalse(editor.is_superuser)
        self.assertTrue(editor.check_password(password))
        self.assertGreaterEqual(len(password), 16)
        self.assertEqual([group.name for group in editor.groups.all()], ["Редактор"])
        self.assertTrue(editor.has_perm("articles.change_article"))
        self.assertFalse(editor.has_perm("auth.change_user"))

    def test_editor_sees_materials_but_not_users_in_admin(self) -> None:
        call_command("setup", stdout=StringIO())
        call_command("add_editor", "angelina", stdout=StringIO())
        self.client.force_login(get_user_model().objects.get(username="angelina"))
        self.assertEqual(self.client.get("/admin/articles/article/add/").status_code, 200)
        self.assertEqual(self.client.get("/admin/auth/user/").status_code, 403)

    def test_duplicate_login_and_missing_setup_are_reported(self) -> None:
        with self.assertRaisesMessage(CommandError, "manage.py setup"):
            call_command("add_editor", "angelina", stdout=StringIO())
        call_command("setup", stdout=StringIO())
        call_command("add_editor", "angelina", stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "уже есть"):
            call_command("add_editor", "angelina", stdout=StringIO())


class TemplateStringsTests(SimpleTestCase):
    """Каждая надпись, которую просит шаблон, должна существовать — иначе на странице появится голый ключ."""

    def _template_sources(self) -> list[tuple[str, str]]:
        return [(path.name, path.read_text(encoding="utf-8")) for path in TEMPLATES_DIR.rglob("*.html")]

    def test_every_translated_key_exists(self) -> None:
        for name, source in self._template_sources():
            for key in re.findall(r"{%\s*t\s+[\"']([^\"']+)[\"']\s*%}", source):
                self.assertIn(key, UI_STRINGS, f"{name}: {key}")

    def test_every_counter_has_three_forms(self) -> None:
        for name, source in self._template_sources():
            for key in re.findall(r"{%\s*ui_count\s+\S+\s+[\"']([^\"']+)[\"']\s*%}", source):
                for form in ("one", "few", "many"):
                    self.assertIn(f"{key}.{form}", UI_STRINGS, f"{name}: {key}.{form}")

    def test_no_unused_strings_left(self) -> None:
        sources = "\n".join(source for _name, source in self._template_sources())
        for key in UI_STRINGS:
            base = re.sub(r"\.(one|few|many)$", "", key)
            self.assertIn(f'"{base}"', sources.replace("'", '"'), f"Надпись {key} нигде не используется")


class SetupCommandTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_setup_prepares_everything(self) -> None:
        call_command("setup", stdout=StringIO())
        admin = get_user_model().objects.get(username=settings.ADMIN_USERNAME)
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.check_password(settings.ADMIN_PASSWORD))
        self.assertEqual(UiString.objects.count(), len(UI_STRINGS))
        self.assertEqual(SiteSettings.objects.count(), 1)
        self.assertEqual(Rubric.objects.count(), 9)
        self.assertEqual(Rubric.objects.filter(show_in_menu=True).count(), 8)

    def test_editor_group_can_edit_materials_but_not_users(self) -> None:
        call_command("setup", stdout=StringIO())
        codenames = set(Group.objects.get(name="Редактор").permissions.values_list("codename", flat=True))
        self.assertIn("change_article", codenames)
        self.assertIn("add_article", codenames)
        self.assertIn("change_uistring", codenames)
        self.assertNotIn("change_user", codenames)
        self.assertNotIn("delete_rubric", codenames)

    def test_second_run_changes_nothing(self) -> None:
        call_command("setup", stdout=StringIO())
        UiString.objects.filter(key="nav.search").update(sah="Исправлено")
        Rubric.objects.filter(slug="khappar").update(name="Переименовано")
        call_command("setup", stdout=StringIO())
        self.assertEqual(UiString.objects.count(), len(UI_STRINGS))
        self.assertEqual(UiString.objects.get(key="nav.search").sah, "Исправлено")
        self.assertEqual(Rubric.objects.get(slug="khappar").name, "Переименовано")
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_existing_admin_password_is_kept_unless_reset_requested(self) -> None:
        call_command("setup", stdout=StringIO())
        admin = get_user_model().objects.get(username=settings.ADMIN_USERNAME)
        admin.set_password("drugoy-parol-123")
        admin.save()
        call_command("setup", stdout=StringIO())
        admin.refresh_from_db()
        self.assertTrue(admin.check_password("drugoy-parol-123"))
        call_command("setup", "--reset-admin-password", stdout=StringIO())
        admin.refresh_from_db()
        self.assertTrue(admin.check_password(settings.ADMIN_PASSWORD))

    def test_default_password_from_developer_database_is_replaced_on_server(self) -> None:
        """Первая выкладка: база приезжает с компьютера с паролем «admin» — на сервере setup обязан его заменить."""
        get_user_model().objects.create_superuser(settings.ADMIN_USERNAME, "", settings.DEFAULT_ADMIN_PASSWORD)
        with override_settings(DEBUG=False, ADMIN_PASSWORD="sluchaynyy-parol-servera"):
            call_command("setup", stdout=StringIO())
            admin = get_user_model().objects.get(username=settings.ADMIN_USERNAME)
            self.assertTrue(admin.check_password("sluchaynyy-parol-servera"))
            assert_admin_password_changed()
