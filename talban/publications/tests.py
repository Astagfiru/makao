from __future__ import annotations

import io
import json
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from articles.models import Article, Rubric

from .extractors import ExtractionError, extract_docx, extract_pdf
from .models import ArticleSubmission, PublicationCertificate
from .moderation import run_algorithmic_moderation
from .processor import process_one_submission
from .publisher import publish_submission


def _make_png_bytes(width: int = 80, height: int = 60) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (40, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


def _make_docx_file(path: Path, paragraphs: list[str], *, with_image: bool = False) -> None:
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    )
    if with_image:
        rels_xml += (
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            'Target="media/image1.png"/>'
        )
    rels_xml += "</Relationships>"

    body_parts = []
    for p in paragraphs:
        body_parts.append(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>")
    if with_image:
        body_parts.append(
            '<w:p><w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="rId1"/>'
            "</w:drawing></w:r></w:p>"
        )

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_parts)}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/_rels/document.xml.rels", rels_xml)
        if with_image:
            zf.writestr("word/media/image1.png", _make_png_bytes())


class PublicationFlowTests(TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.rubric = Rubric.objects.create(name="Методика", slug="metodika", show_in_menu=True)
        self.long_text = (
            "Якутский язык и культура занимают важное место в школьном образовании Республики Саха. "
            "Данная методическая разработка посвящена проведению интегрированного урока с опорой на фольклор, "
            "литературное чтение и проектную деятельность учащихся младших и средних классов. "
        ) * 4

    def _create_submission(self, *, paid: bool = False) -> tuple[ArticleSubmission, str]:
        raw_token, token_hash = ArticleSubmission.generate_token()
        sub = ArticleSubmission.objects.create(
            access_token_hash=token_hash,
            author_full_name="Иванова Мария Петровна",
            author_email="maria@example.ru",
            author_position="Учитель",
            author_institution="СОШ № 2",
            rubric=self.rubric,
            offer_accepted=True,
            offer_accepted_at=timezone.now(),
            fee_amount=800,
            payment_status=ArticleSubmission.PAYMENT_PAID if paid else ArticleSubmission.PAYMENT_PENDING,
            status=(
                ArticleSubmission.STATUS_READY_FOR_UPLOAD
                if paid
                else ArticleSubmission.STATUS_AWAITING_PAYMENT
            ),
            paid_at=timezone.now() if paid else None,
        )
        return sub, raw_token

    def test_pay_first_blocks_upload_and_publish_before_payment(self) -> None:
        sub, token = self._create_submission(paid=False)
        resp = self.client.get(reverse("publications:magic_link", args=[token]))
        self.assertEqual(resp.status_code, 302)

        upload_resp = self.client.post(
            reverse("publications:upload"),
            {"manual_title": "Заголовок", "manual_text": self.long_text},
        )
        self.assertEqual(upload_resp.status_code, 403)

        pub_resp = self.client.post(reverse("publications:publish"))
        self.assertEqual(pub_resp.status_code, 403)

    def test_magic_link_hashing_cookie_noindex_and_expiry(self) -> None:
        sub, token = self._create_submission(paid=True)
        self.assertNotEqual(sub.access_token_hash, token)

        resp = self.client.get(reverse("publications:magic_link", args=[token]))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("talban_draft", resp.cookies)

        ws = self.client.get(reverse("publications:workspace"))
        self.assertEqual(ws.status_code, 200)
        self.assertEqual(ws["X-Robots-Tag"], "noindex, nofollow")
        self.assertContains(ws, '<meta name="robots" content="noindex, nofollow">')

        # Expired token is rejected
        sub.token_expires_at = timezone.now() - timedelta(minutes=1)
        sub.save(update_fields=["token_expires_at"])
        bad = self.client.get(reverse("publications:magic_link", args=[token]))
        self.assertEqual(bad.status_code, 404)

    @override_settings(YOOKASSA_ENABLED=True, YOOKASSA_SHOP_ID="12345", YOOKASSA_SECRET_KEY="secret")
    def test_unified_yookassa_webhook_routes_publication(self) -> None:
        sub, _ = self._create_submission(paid=False)
        sub.yookassa_payment_id = "pay_pub_001"
        sub.save(update_fields=["yookassa_payment_id"])

        fake_payment = {
            "id": "pay_pub_001",
            "status": "succeeded",
            "paid": True,
            "amount": {"value": f"{sub.fee_amount:.2f}", "currency": "RUB"},
            "recipient": {"account_id": "12345"},
            "metadata": {
                "kind": "article_publication",
                "submission_id": str(sub.pk),
                "public_number": sub.public_number,
            },
        }
        with patch("core.yookassa.YooKassaClient.get_payment", return_value=fake_payment):
            resp = self.client.post(
                reverse("contests:yookassa_webhook"),
                data=json.dumps({"event": "payment.succeeded", "object": {"id": "pay_pub_001"}}),
                content_type="application/json",
            )
        self.assertEqual(resp.status_code, 200)
        sub.refresh_from_db()
        self.assertEqual(sub.payment_status, ArticleSubmission.PAYMENT_PAID)
        self.assertEqual(sub.status, ArticleSubmission.STATUS_READY_FOR_UPLOAD)

    def test_docx_extraction_webp_and_zip_bomb_protection(self) -> None:
        with override_settings(MEDIA_ROOT=Path(self.temp_dir.name)):
            docx_path = Path(self.temp_dir.name) / "article.docx"
            _make_docx_file(docx_path, ["Заголовок статьи", self.long_text], with_image=True)
            extracted = extract_docx(docx_path)
            self.assertIn("[[IMG_1]]", extracted.text)
            self.assertEqual(len(extracted.images), 1)
            self.assertTrue(extracted.images[0]["url"].endswith(".webp"))

            # Zip bomb (> 500 entries)
            bomb_path = Path(self.temp_dir.name) / "bomb.docx"
            with zipfile.ZipFile(bomb_path, "w") as zf:
                for i in range(505):
                    zf.writestr(f"entry_{i}.txt", "x")
            with self.assertRaises(ExtractionError):
                extract_docx(bomb_path)

    def test_pdf_text_extraction_and_scan_rejection(self) -> None:
        # Scan PDF (image-only PDF created by Pillow -> 0 text layer)
        scan_pdf = Path(self.temp_dir.name) / "scan.pdf"
        Image.new("RGB", (400, 500), (255, 255, 255)).save(scan_pdf, format="PDF")
        with self.assertRaises(ExtractionError):
            extract_pdf(scan_pdf)

        # Text-layer PDF (mocked PdfReader)
        fake_page = MagicMock()
        fake_page.extract_text.return_value = "Заголовок PDF\n" + self.long_text
        fake_reader = MagicMock()
        fake_reader.is_encrypted = False
        fake_reader.pages = [fake_page]
        with patch("publications.extractors.PdfReader", return_value=fake_reader):
            extracted = extract_pdf(scan_pdf)
        self.assertIn("Заголовок PDF", extracted.text)

    @override_settings(DEEPSEEK_ENABLED=True, DEEPSEEK_API_KEY="ds-test-key")
    def test_algorithmic_moderation_rejects_before_deepseek(self) -> None:
        sub, _ = self._create_submission(paid=True)
        sub.status = ArticleSubmission.STATUS_QUEUED
        sub.draft_title = "Коротко"
        sub.draft_html = "Привет мир казино 1xbet"
        sub.save()

        with patch("publications.deepseek.urlopen") as mock_urlopen:
            ok = process_one_submission(sub.pk)
        self.assertTrue(ok)
        mock_urlopen.assert_not_called()
        sub.refresh_from_db()
        self.assertEqual(sub.status, ArticleSubmission.STATUS_REJECTED_AUTO)
        self.assertEqual(sub.ai_calls_count, 0)

        short_res = run_algorithmic_moderation("Тест", "Мало")
        self.assertEqual(short_res.status, "reject")

    @override_settings(DEEPSEEK_ENABLED=True, DEEPSEEK_API_KEY="ds-test-key")
    def test_deepseek_mock_placeholder_preservation_and_xss_cleanup(self) -> None:
        with override_settings(MEDIA_ROOT=Path(self.temp_dir.name)):
            sub, _ = self._create_submission(paid=True)
            docx_path = Path(self.temp_dir.name) / "good.docx"
            _make_docx_file(docx_path, ["Урок родного языка", self.long_text], with_image=True)
            with open(docx_path, "rb") as fp:
                sub.source_file.save("good.docx", SimpleUploadedFile("good.docx", fp.read()), save=False)
            sub.status = ArticleSubmission.STATUS_QUEUED
            sub.save()

            ds_payload = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "title": "Урок родного языка",
                                    "lead": "Краткое описание урока.",
                                    "blocks": [
                                        {"t": "h2", "c": "Введение<script>alert(1)</script>"},
                                        {"t": "p", "c": self.long_text},
                                        # Intentionally omit [[IMG_1]] to verify auto-recovery
                                    ],
                                    "mod": "ok",
                                    "reason": "",
                                }
                            )
                        }
                    }
                ],
                "usage": {"total_tokens": 320},
            }
            fake_resp = MagicMock()
            fake_resp.__enter__.return_value = fake_resp
            fake_resp.read.return_value = json.dumps(ds_payload).encode("utf-8")

            with patch("publications.deepseek.urlopen", return_value=fake_resp):
                ok = process_one_submission(sub.pk)

            self.assertTrue(ok)
            sub.refresh_from_db()
            self.assertEqual(sub.status, ArticleSubmission.STATUS_PUBLISHED)
            self.assertIsNotNone(sub.article)
            self.assertTrue(sub.article.is_published)
            self.assertTrue(sub.article.is_paid_priority)
            self.assertEqual(sub.ai_tokens_used, 320)
            self.assertNotIn("<script>", sub.draft_html)
            self.assertIn(".webp", sub.draft_html)

    def test_auto_publish_jpeg_certificate_and_homepage_priority(self) -> None:
        with override_settings(
            CONTEST_UPLOADS_ROOT=Path(self.temp_dir.name),
            MEDIA_ROOT=Path(self.temp_dir.name),
            EMAIL_ENABLED=False,
        ):
            sub, token = self._create_submission(paid=True)
            sub.status = ArticleSubmission.STATUS_NEEDS_EDIT
            sub.draft_title = "Приоритетная авторская статья"
            sub.draft_lead = "Краткий анонс приоритетной статьи."
            sub.draft_html = f"<p>{self.long_text}</p>"
            sub.save()

            article = publish_submission(sub.pk)
            self.assertTrue(article.is_published)
            self.assertTrue(article.is_paid_priority)

            cert = PublicationCertificate.objects.get(submission=sub)
            self.assertTrue(cert.registration_number.startswith("TLB-"))
            with cert.certificate_file.open("rb") as fp:
                jpg_bytes = fp.read()
            self.assertTrue(jpg_bytes.startswith(b"\xff\xd8\xff"))

            # Download endpoint returns image/jpeg
            self.client.get(reverse("publications:magic_link", args=[token]))
            dl = self.client.get(reverse("publications:certificate"))
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl["Content-Type"], "image/jpeg")

            # Public verification endpoint /c/<reg_number>/ works for published articles
            verify_resp = self.client.get(reverse("publications:verify_certificate", args=[cert.registration_number]))
            self.assertEqual(verify_resp.status_code, 200)
            self.assertContains(verify_resp, cert.registration_number)
            self.assertContains(verify_resp, "Сертификат действителен")

            # Homepage shows paid_priority above carousel without duplicates
            khappar = Rubric.objects.create(name="Хаппар", slug="khappar", show_in_menu=True)
            regular = Article.objects.create(
                title="Обычная статья",
                body=f"<p>{self.long_text}</p>",
                is_published=True,
                is_paid_priority=False,
            )
            regular.rubrics.add(khappar)

            home_resp = self.client.get(reverse("articles:home"))
            self.assertEqual(home_resp.status_code, 200)
            html = home_resp.content.decode("utf-8")
            self.assertIn("paid-priority", html)
            self.assertEqual(html.count("Приоритетная авторская статья"), 1)
            self.assertNotIn("promo-card--publish", html)
            self.assertNotIn("side-box--publish", html)

    @override_settings(
        YOOKASSA_ENABLED=True,
        YOOKASSA_SHOP_ID="12345",
        YOOKASSA_SECRET_KEY="secret",
        NALOG_RECEIPTS_ENABLED=True,
    )
    def test_152fz_consents_and_moy_nalog_queueing(self) -> None:
        # Missing 152-FZ consent checkboxes must reject the form
        bad_resp = self.client.post(
            reverse("publications:start"),
            {
                "author_full_name": "Тестов Иван",
                "author_email": "ivan@example.ru",
                "rubric": self.rubric.pk,
                "offer_accepted": "on",
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertEqual(ArticleSubmission.objects.count(), 0)

        # With all 3 checkboxes -> creates submission with consent audit fields
        with patch("publications.views.create_or_reuse_submission_payment") as mock_pay:
            mock_pay.return_value = (None, "https://yookassa.ru/checkout/test")
            ok_resp = self.client.post(
                reverse("publications:start"),
                {
                    "author_full_name": "Тестов Иван",
                    "author_phone": "+7 (914) 827-54-67",
                    "author_email": "ivan@example.ru",
                    "rubric": self.rubric.pk,
                    "offer_accepted": "on",
                    "consent_personal_data": "on",
                    "consent_dissemination": "on",
                },
            )
        self.assertEqual(ok_resp.status_code, 302)
        sub = ArticleSubmission.objects.get()
        self.assertTrue(sub.consent_personal_data)
        self.assertTrue(sub.consent_dissemination)
        self.assertTrue(bool(sub.consent_policy_version))

        # Payment verification queues Moy Nalog receipt when enabled
        sub.yookassa_payment_id = "pay_nalog_01"
        sub.save(update_fields=["yookassa_payment_id"])
        fake_payment = {
            "id": "pay_nalog_01",
            "status": "succeeded",
            "paid": True,
            "amount": {"value": f"{sub.fee_amount:.2f}", "currency": "RUB"},
            "recipient": {"account_id": "12345"},
            "metadata": {
                "kind": "article_publication",
                "submission_id": str(sub.pk),
                "public_number": sub.public_number,
            },
        }
        with patch("core.yookassa.YooKassaClient.get_payment", return_value=fake_payment):
            from .payments import verify_and_mark_submission_payment
            verify_and_mark_submission_payment("pay_nalog_01")
        sub.refresh_from_db()
        self.assertTrue(sub.moy_nalog_receipt_requested)
        self.assertEqual(sub.moy_nalog_receipt_status, "queued")

    def test_sidebar_contest_banner_russian_and_sakha(self) -> None:
        from datetime import date
        from contests.models import Contest

        Contest.objects.create(
            title_ru="Творчество без границ",
            title_sah="Кыраныыссата суох айар үлэ",
            slug="tvorchestvo-test",
            summary_ru="Описание конкурса",
            summary_sah="Куонкурус туһунан",
            starts_on=date(2026, 12, 7),
            ends_on=date(2027, 1, 15),
            fee=250,
            is_published=True,
        )
        ru_resp = self.client.get(reverse("articles:home"))
        self.assertContains(ru_resp, "side-box--contest")
        self.assertContains(ru_resp, "Творчество без границ")

        self.client.cookies["talban_lang"] = "sah"
        sah_resp = self.client.get(reverse("articles:home"))
        self.assertContains(sah_resp, "Кыраныыссата суох айар үлэ")
        self.assertContains(sah_resp, "Куонкуруска кытын")

