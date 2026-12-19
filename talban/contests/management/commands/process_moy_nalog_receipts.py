from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from contests.models import ContestApplication
from contests.payment_processing import process_moy_nalog_receipt
from courses.models import CourseEnrollment
from courses.payments import process_enrollment_moy_nalog_receipt
from publications.models import ArticleSubmission
from publications.payments import process_submission_moy_nalog_receipt


class Command(BaseCommand):
    help = "Retry queued My Tax receipts for confirmed YooKassa payments (contests and publications)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=25)

    def handle(self, *args, **options):
        if not settings.NALOG_RECEIPTS_ENABLED:
            self.stdout.write("My Tax receipt registration is disabled.")
            return
        now = timezone.now()
        limit = max(1, options["limit"])
        applications = ContestApplication.objects.filter(
            payment_status=ContestApplication.STATUS_PAID,
            moy_nalog_receipt_requested=True,
            moy_nalog_receipt_issued=False,
        ).exclude(moy_nalog_receipt_status="review").filter(
            Q(moy_nalog_receipt_retry_at__isnull=True) | Q(moy_nalog_receipt_retry_at__lte=now)
        ).order_by("moy_nalog_receipt_retry_at", "paid_at", "id")
        processed = 0
        for application_id in applications.values_list("id", flat=True)[:limit]:
            try:
                process_moy_nalog_receipt(application_id)
                processed += 1
            except Exception:
                # The worker must continue processing the rest of the queue.
                self.stderr.write(f"Receipt job failed for application id={application_id}.")

        submissions = ArticleSubmission.objects.filter(
            payment_status=ArticleSubmission.PAYMENT_PAID,
            moy_nalog_receipt_requested=True,
            moy_nalog_receipt_issued=False,
        ).exclude(moy_nalog_receipt_status="review").filter(
            Q(moy_nalog_receipt_retry_at__isnull=True) | Q(moy_nalog_receipt_retry_at__lte=now)
        ).order_by("moy_nalog_receipt_retry_at", "paid_at", "id")
        for submission_id in submissions.values_list("id", flat=True)[:limit]:
            try:
                process_submission_moy_nalog_receipt(submission_id)
                processed += 1
            except Exception:
                self.stderr.write(f"Receipt job failed for publication submission id={submission_id}.")

        enrollments = CourseEnrollment.objects.filter(
            payment_status=CourseEnrollment.PAYMENT_PAID,
            moy_nalog_receipt_requested=True,
            moy_nalog_receipt_issued=False,
        ).exclude(moy_nalog_receipt_status="review").filter(
            Q(moy_nalog_receipt_retry_at__isnull=True) | Q(moy_nalog_receipt_retry_at__lte=now)
        ).order_by("moy_nalog_receipt_retry_at", "paid_at", "id")
        for enrollment_id in enrollments.values_list("id", flat=True)[:limit]:
            try:
                process_enrollment_moy_nalog_receipt(enrollment_id)
                processed += 1
            except Exception:
                self.stderr.write(f"Receipt job failed for course enrollment id={enrollment_id}.")
        self.stdout.write(f"Checked {processed} My Tax receipt job(s).")
