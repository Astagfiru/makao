from __future__ import annotations

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from articles.models import Article, Rubric
from publications.certificates import CertificateData, render_publication_certificate_jpg
from publications.mailers import send_magic_link_email, send_published_email
from publications.models import ArticleSubmission, PublicationCertificate

DEMO_PUBLIC_NUMBER = "PUB-DEMO-0001"
DEMO_REG_NUMBER = "TLB-2026-DEMO01"


class Command(BaseCommand):
    help = "Создаёт или обновляет невидимую для посетителей (is_published=False) оплаченную демо-публикацию и её JPG-сертификат."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", default="", help="Указать e-mail автора для демо-заявки.")
        parser.add_argument(
            "--send-test-emails",
            action="store_true",
            help="Отправить примеры брендированных писем (доступ в кабинет и публикация с сертификатом JPG) на e-mail заявки.",
        )

    def handle(self, *args, **options) -> None:
        rubric = Rubric.objects.order_by("order", "id").first()
        if rubric is None:
            rubric = Rubric.objects.create(name="Методика", slug="metodika", show_in_menu=True)

        now = timezone.now()
        title = "Использование якутского фольклора на уроках родного языка в 5–7 классах (демо)"
        author_name = "Семёнова Айталина Николаевна"
        position = "учитель родного языка и литературы"
        institution = "МБОУ «СОШ № 2», г. Якутск"
        email = (options.get("email") or "").strip()
        body_html = (
            "<p>Демонстрационная оплаченная статья (скрыта от посетителей сайта для проверки в админке).</p>"
            "<p>В материале рассматриваются приёмы включения олонхо, пословиц и загадок в учебные задания "
            "по развитию связной речи учащихся на родном языке.</p>"
        )

        raw_token, token_hash = ArticleSubmission.generate_token()

        with transaction.atomic():
            sub = ArticleSubmission.objects.filter(public_number=DEMO_PUBLIC_NUMBER).first()
            if sub is None:
                sub = ArticleSubmission(
                    public_number=DEMO_PUBLIC_NUMBER,
                    access_token_hash=token_hash,
                )
            elif options.get("send_test_emails"):
                sub.access_token_hash = token_hash

            sub.author_full_name = author_name
            sub.author_email = email or sub.author_email or "demo@talban.ru"
            sub.author_position = position
            sub.author_institution = institution
            sub.rubric = rubric
            sub.offer_accepted = True
            sub.offer_accepted_at = sub.offer_accepted_at or now
            sub.offer_version = settings.PUBLICATION_OFFER_VERSION
            sub.consent_personal_data = True
            sub.consent_dissemination = True
            sub.consent_policy_version = settings.CONTEST_POLICY_VERSION
            sub.consent_given_at = sub.consent_given_at or now
            sub.fee_amount = settings.PUBLICATION_FEE_RUB
            sub.payment_status = ArticleSubmission.PAYMENT_PAID
            sub.yookassa_payment_status = "succeeded"
            sub.paid_at = sub.paid_at or now
            sub.status = ArticleSubmission.STATUS_PUBLISHED
            sub.moderation_status = ArticleSubmission.MODERATION_OK
            sub.draft_title = title
            sub.draft_lead = "Демонстрационный материал для проверки оформления и сертификата в админке."
            sub.draft_html = body_html
            sub.published_at = sub.published_at or now

            article = sub.article
            if article is None:
                article = Article(
                    title=title,
                    author_name=f"{author_name} ({position}, {institution})"[:150],
                    lead=sub.draft_lead,
                    body=body_html,
                    published_at=now,
                    is_published=False,
                    is_paid_priority=True,
                )
            else:
                article.title = title
                article.author_name = f"{author_name} ({position}, {institution})"[:150]
                article.lead = sub.draft_lead
                article.body = body_html
                article.is_published = False
                article.is_paid_priority = True
            article.save()
            article.rubrics.set([rubric])

            sub.article = article
            sub.save()

            article_url = f"{settings.SITE_URL.rstrip('/')}{article.get_absolute_url()}"
            cert_data = CertificateData(
                registration_number=DEMO_REG_NUMBER,
                author_name=author_name,
                author_details=f"{position}, {institution}",
                article_title=article.title,
                rubric_name=rubric.name,
                published_date=timezone.localdate(now).strftime("%d.%m.%Y"),
                article_url=article_url,
                location_year=f"Якутск, {timezone.localdate(now).year} г.",
            )
            jpg_bytes = render_publication_certificate_jpg(cert_data)

            cert = PublicationCertificate.objects.filter(submission=sub).first()
            if cert is None:
                cert = PublicationCertificate(
                    submission=sub,
                    article=article,
                    registration_number=DEMO_REG_NUMBER,
                    issued_at=now,
                    article_url=article_url,
                )
            else:
                cert.article = article
                cert.registration_number = DEMO_REG_NUMBER
                cert.article_url = article_url
            if cert.certificate_file:
                cert.certificate_file.delete(save=False)
            cert.certificate_file.save(f"{DEMO_REG_NUMBER}.jpg", ContentFile(jpg_bytes), save=True)

        self.stdout.write(
            self.style.SUCCESS(
                f"Демо-заявка готова (скрыта от посетителей: Article.is_published=False):\n"
                f"  Заявка: /admin/publications/articlesubmission/{sub.pk}/change/\n"
                f"  Сертификат: /admin/publications/publicationcertificate/{cert.pk}/change/\n"
                f"  Статья (видна только редактору): {article.get_absolute_url()}\n"
                f"  Файл JPG: {cert.certificate_file.path}"
            )
        )

        if options.get("send_test_emails"):
            magic_url = f"{settings.SITE_URL.rstrip('/')}{reverse('publications:magic_link', args=[raw_token])}"
            sent1 = send_magic_link_email(sub, magic_url, payment_confirmed=True)
            sent2 = send_published_email(sub, cert, jpg_bytes)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Тестовые письма отправлены на {sub.author_email}: magic_link={sent1}, published+JPG={sent2}"
                )
            )
