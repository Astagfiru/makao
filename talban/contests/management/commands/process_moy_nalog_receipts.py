from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from contests.models import ContestApplication
from contests.payment_processing import process_moy_nalog_receipt


class Command(BaseCommand):
    help = "Retry queued My Tax receipts for confirmed YooKassa payments."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=25)

    def handle(self, *args, **options):
        if not settings.NALOG_RECEIPTS_ENABLED:
            self.stdout.write("My Tax receipt registration is disabled.")
            return
        now = timezone.now()
        applications = ContestApplication.objects.filter(
            payment_status=ContestApplication.STATUS_PAID,
            moy_nalog_receipt_requested=True,
            moy_nalog_receipt_issued=False,
        ).exclude(moy_nalog_receipt_status="review").filter(
            Q(moy_nalog_receipt_retry_at__isnull=True) | Q(moy_nalog_receipt_retry_at__lte=now)
        ).order_by("moy_nalog_receipt_retry_at", "paid_at", "id")
        processed = 0
        for application_id in applications.values_list("id", flat=True)[:max(1, options["limit"])]:
            try:
                process_moy_nalog_receipt(application_id)
                processed += 1
            except Exception:
                # The worker must continue processing the rest of the queue.
                self.stderr.write(f"Receipt job failed for application id={application_id}.")
        self.stdout.write(f"Checked {processed} My Tax receipt job(s).")
