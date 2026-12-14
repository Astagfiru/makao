from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from contests.models import ContestApplication
from contests.payment_processing import process_award_package


class Command(BaseCommand):
    help = "Retry award-package emails after confirmed contest payments."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=25)

    def handle(self, *args, **options):
        if not settings.EMAIL_ENABLED:
            self.stdout.write("Award package email is disabled.")
            return
        now = timezone.now()
        stale_sending = Q(
            award_package_status="sending",
            award_package_last_attempt_at__lte=now - timedelta(minutes=3),
        )
        queued = Q(award_package_status="queued") & (
            Q(award_package_retry_at__isnull=True) | Q(award_package_retry_at__lte=now)
        )
        ids = ContestApplication.objects.filter(
            payment_status=ContestApplication.STATUS_PAID,
        ).filter(queued | stale_sending).order_by("award_package_retry_at", "paid_at", "id").values_list(
            "id", flat=True
        )[:max(1, options["limit"])]
        processed = 0
        for application_id in ids:
            try:
                process_award_package(application_id)
                processed += 1
            except Exception:
                self.stderr.write(f"Award email job failed for application id={application_id}.")
        self.stdout.write(f"Checked {processed} award email job(s).")
