"""Idempotent management command to seed/update the flagship course and attach video files."""
from __future__ import annotations

from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand

from courses.models import Course, CourseLesson
from courses.seed_data import COURSE_DATA, LESSONS_DATA


class Command(BaseCommand):
    help = "Создаёт/обновляет базовый платный курс «Талбан» (9 уроков) и прикрепляет видеофайлы из --videos-dir."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--videos-dir",
            type=str,
            default="",
            help="Папка с готовыми файлами lesson_01.mp4 .. lesson_09.mp4 для загрузки в хранилище.",
        )
        parser.add_argument(
            "--overwrite-videos",
            action="store_true",
            help="Перезаписать уже прикреплённые видеофайлы.",
        )

    def handle(self, *args, **options) -> None:
        course, created = Course.objects.update_or_create(
            slug=COURSE_DATA["slug"],
            defaults={
                "title_ru": COURSE_DATA["title_ru"],
                "title_sah": COURSE_DATA["title_sah"],
                "subtitle_ru": COURSE_DATA["subtitle_ru"],
                "subtitle_sah": COURSE_DATA["subtitle_sah"],
                "description_ru": COURSE_DATA["description_ru"],
                "description_sah": COURSE_DATA["description_sah"],
                "author_name_ru": COURSE_DATA["author_name_ru"],
                "author_name_sah": COURSE_DATA["author_name_sah"],
                "author_bio_ru": COURSE_DATA["author_bio_ru"],
                "author_bio_sah": COURSE_DATA["author_bio_sah"],
                "price_rub": COURSE_DATA["price_rub"],
                "assignment_title_ru": COURSE_DATA["assignment_title_ru"],
                "assignment_title_sah": COURSE_DATA["assignment_title_sah"],
                "assignment_body_ru": COURSE_DATA["assignment_body_ru"],
                "assignment_body_sah": COURSE_DATA["assignment_body_sah"],
                "certificate_title_ru": COURSE_DATA["certificate_title_ru"],
                "certificate_title_sah": COURSE_DATA["certificate_title_sah"],
                "is_published": True,
                "is_featured": True,
                "order": 1,
            },
        )
        action = "Created" if created else "Updated"
        self.stdout.write(f"{action} course: {course.title_ru}")

        videos_dir = Path(options["videos_dir"]) if options["videos_dir"] else None
        overwrite_videos = bool(options["overwrite_videos"])

        for item in LESSONS_DATA:
            lesson, _ = CourseLesson.objects.update_or_create(
                course=course,
                slug=item["slug"],
                defaults={
                    "order": item["order"],
                    "title_ru": item["title_ru"],
                    "title_sah": item["title_sah"],
                    "duration_label": item["duration_label"],
                    "summary_ru": item["summary_ru"],
                    "summary_sah": item["summary_sah"],
                    "key_points_ru": item["key_points_ru"],
                    "key_points_sah": item["key_points_sah"],
                },
            )
            if videos_dir:
                vpath = videos_dir / item["video_filename"]
                if vpath.is_file() and (overwrite_videos or not lesson.video_file):
                    with open(vpath, "rb") as fh:
                        lesson.video_file.save(item["video_filename"], File(fh), save=True)
                    self.stdout.write(f"  [VIDEO] Attached {item['video_filename']} -> lesson {lesson.order}")
                elif not vpath.is_file():
                    self.stdout.write(self.style.WARNING(f"  [MISS] {vpath} not found"))
        self.stdout.write(self.style.SUCCESS("seed_course completed."))
