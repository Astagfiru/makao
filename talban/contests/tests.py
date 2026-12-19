import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse


class ContestAjaxUploadTests(TestCase):
    def test_invalid_ajax_submission_returns_json_errors(self):
        response = self.client.post(
            reverse("contests:list"),
            {},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 400)
        payload = response.json()
        self.assertFalse(payload["ok"])
        self.assertIn("applicant_full_name", payload["errors"])


class PaymentHandoffPageTests(TestCase):
    def test_payment_page_waits_for_an_explicit_active_form_submit(self):
        html = render_to_string(
            "contests/redirect_to_payment.html",
            {
                "summary": {
                    "public_number": "TB-2026-TEST01",
                    "contest_title": "Конкурс",
                    "nomination_name": "Номинация",
                    "fee_display": "250",
                },
                "pay_url": "https://www.payanyway.ru/assistant.htm",
                "pay_fields": {"MNT_ID": "test", "MNT_AMOUNT": "250.00"},
                "pay_is_test": False,
                "operator": {"email": "help@example.test"},
            },
        )

        self.assertIn('action="https://www.payanyway.ru/assistant.htm" target="_self"', html)
        self.assertIn('class="payment-button" type="submit"', html)
        self.assertNotIn("disabled", html)
        self.assertNotIn("<script", html)


class EmbeddedPayAnyWayReturnTests(TestCase):
    def test_embedded_success_is_framable_only_by_same_site(self):
        response = self.client.get(reverse("contests:payanyway_success"), {"embedded": "1"})

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("X-Frame-Options", response)
        self.assertIn("frame-ancestors 'self'", response["Content-Security-Policy"])
        self.assertContains(response, "Оплата принята")

    def test_embedded_failure_has_compact_return_page(self):
        response = self.client.get(reverse("contests:payanyway_fail"), {"embedded": "1"})

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("X-Frame-Options", response)
        self.assertContains(response, "Оплата не завершена")
        self.assertContains(response, "Заявка и файл уже сохранены")

class YooKassaIntegrationTests(TestCase):
    @override_settings(
        YOOKASSA_SHOP_ID="test-shop",
        YOOKASSA_SECRET_KEY="test-secret",
        YOOKASSA_API_URL="https://api.yookassa.ru/v3",
        YOOKASSA_RETURN_URL="https://talban.ru/konkursy/yookassa/return/",
    )
    def test_create_payment_uses_redirect_amount_metadata_and_idempotency(self):
        from .yookassa import YooKassaClient

        app = SimpleNamespace(
            pk=17,
            public_number="TB-2026-TEST01",
            fee_amount=Decimal("250.00"),
            contest=SimpleNamespace(title_ru="Contest"),
        )
        with patch.object(YooKassaClient, "_request", return_value={"id": "payment"}) as request:
            YooKassaClient().create_payment(app, idempotence_key="idempotency-uuid")

        args, kwargs = request.call_args
        self.assertEqual(args[:2], ("POST", "payments"))
        self.assertEqual(kwargs["idempotence_key"], "idempotency-uuid")
        self.assertEqual(kwargs["payload"]["amount"], {"value": "250.00", "currency": "RUB"})
        self.assertEqual(kwargs["payload"]["confirmation"]["type"], "redirect")
        self.assertEqual(kwargs["payload"]["metadata"]["public_number"], app.public_number)
        self.assertNotIn("receipt", kwargs["payload"])

    @override_settings(YOOKASSA_ENABLED=True)
    @patch("contests.views.verify_and_mark_yookassa_payment")
    def test_success_webhook_fetches_authoritative_payment_before_ack(self, verify):
        response = self.client.post(
            reverse("contests:yookassa_webhook"),
            data=json.dumps({"event": "payment.succeeded", "object": {"id": "payment-id"}}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        verify.assert_called_once_with("payment-id")

    @override_settings(YOOKASSA_ENABLED=True)
    def test_malformed_webhook_is_rejected(self):
        response = self.client.post(reverse("contests:yookassa_webhook"), data="{", content_type="application/json")

        self.assertEqual(response.status_code, 400)

class MyTaxClientTests(TestCase):
    @override_settings(NALOG_INN="123456789012", NALOG_API_URL="https://lknpd.nalog.ru/api/v1")
    def test_income_request_uses_decimal_string_and_individual_client(self):
        from django.utils import timezone
        from .moy_nalog import MyTaxClient

        client = MyTaxClient()
        with patch.object(client, "request", return_value={"approvedReceiptUuid": "receipt-uuid"}) as request:
            result = client.create_income(
                service_name="Contest fee TB-2026-TEST01",
                amount=Decimal("250.00"),
                operation_time=timezone.now(),
            )

        args, kwargs = request.call_args
        self.assertEqual(args[:2], ("POST", "income"))
        self.assertEqual(kwargs["payload"]["paymentType"], "CASH")
        self.assertEqual(kwargs["payload"]["totalAmount"], "250.00")
        self.assertEqual(kwargs["payload"]["services"][0]["amount"], "250.00")
        self.assertEqual(kwargs["payload"]["client"]["incomeType"], "FROM_INDIVIDUAL")
        self.assertEqual(result["uuid"], "receipt-uuid")
        self.assertTrue(result["url"].endswith("/receipt/123456789012/receipt-uuid/print"))

