from datetime import timedelta
import logging

from django.core.management.base import BaseCommand
from django.utils import timezone

from contests.models import ContestApplication

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Удаляет неоплаченные черновики конкурсных заявок (и их файлы в S3) старше заданного числа часов."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--hours",
            type=int,
            default=24,
            help="Возраст неоплаченной заявки в часах, после которого она удаляется (по умолчанию 24).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Только посчитать подходящие заявки без удаления.",
        )

    def handle(self, *args, **options) -> None:
        hours = max(0, int(options["hours"]))
        dry_run = bool(options["dry_run"])
        cutoff = timezone.now() - timedelta(hours=hours)

        queryset = ContestApplication.objects.filter(
            payment_status=ContestApplication.STATUS_PENDING,
            payment_method__in=(ContestApplication.PAYMENT_PAYANYWAY, ContestApplication.PAYMENT_ROBOKASSA),
            fee_amount__gt=0,
            created_at__lt=cutoff,
        )

        if dry_run:
            count = queryset.count()
            self.stdout.write(f"Найдено неоплаченных черновиков старше {hours} ч: {count}")
            return

        deleted_count = 0
        for application in queryset.iterator():
            if application.work_file:
                try:
                    application.work_file.delete(save=False)
                except Exception as exc:
                    logger.warning("Не удалось удалить файл работы для заявки %s: %s", application.public_number, exc)
            application.delete()
            deleted_count += 1

        if deleted_count:
            logger.info("Удалено неоплаченных черновиков заявок: %s", deleted_count)
        self.stdout.write(f"Удалено неоплаченных черновиков: {deleted_count}")
