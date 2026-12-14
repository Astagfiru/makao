from django.core.management.base import BaseCommand, CommandParser

from publications.processor import process_one_submission


class Command(BaseCommand):
    help = "Обрабатывает оплаченные заявки на публикацию статей по одной за запуск."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--limit", type=int, default=1, help="Максимум заявок за один запуск.")

    def handle(self, *args, **options) -> None:
        limit = max(1, min(int(options["limit"]), 20))
        processed = 0
        for _ in range(limit):
            if not process_one_submission():
                break
            processed += 1
        self.stdout.write(f"Обработано заявок: {processed}")
