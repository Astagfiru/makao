# Платные курсы портала «Талбан» (`courses/`)

Модульное приложение для запуска авторских онлайн-курсов с оплатой, личным кабинетом, приватным хранением видео, итоговым заданием и выдачей именных сертификатов с проверкой по коду.

## Архитектура

- **Конструктор курсов в админке (`courses/admin.py`)**:
  - `Course` — карточка курса (двуязычные поля `ru`/`sah`, цена, описание, автор, итоговое задание `Сорудах`, формулировка для сертификата, флаг `is_featured` для промо-карусели на сайте).
  - `CourseLesson` (inline внутри `CourseAdmin`) — уроки с порядковым номером, длительностью, видеофайлом, кратким конспектом и тезисами.
  - Можно создавать неограниченное количество курсов и уроков без правок кода.
- **Приватное хранилище видео (`courses/storage.py`)**:
  - При `CONTEST_S3_ENABLED=True` видео хранятся в приватном S3-бакете (`location="course-videos"`) и отдаются в `<video>` по временной подписанной ссылке (2 часа).
  - В `core/middleware.py` origin `AWS_S3_ENDPOINT_URL` автоматически добавляется в директиву `media-src` заголовка CSP.
  - Локально (без S3) видео хранятся в `CONTEST_UPLOADS_ROOT/course-videos` и отдаются с поддержкой HTTP Range через `courses.views.stream_lesson_video`.
- **Оплата и чеки (`courses/payments.py`, `contests/views.py`)**:
  - Используется `core.yookassa.YooKassaClient` (`metadata.kind = "course_enrollment"`).
  - Вебхук `/api/payments/yookassa/webhook` и страница возврата `/kursy/yookassa/return/` проверяют статус платежа через API ЮKassa, активируют доступ и отправляют письмо со ссылкой входа.
  - При `NALOG_RECEIPTS_ENABLED=True` чек ставится в общую очередь `process_moy_nalog_receipts`.
- **Личный кабинет и восстановление доступа (`courses/views.py`, `courses/mailers.py`)**:
  - Вход по персональной ссылке `/kursy/dostup/<token>/` с установкой подписанной `HttpOnly` cookie `talban_course` (365 дней).
  - Самостоятельное восстановление доступа по e-mail на `/kursy/vhod/` (с rate-limit через `core.throttle`).
  - Отслеживание пройденных уроков и кнопка завершения итогового задания с автоматической выдачей JPG-сертификата (`TLB-C-YYYY-XXXXXX`).
- **Проверка сертификатов (`publications/views.py`)**:
  - Единый реестр `/c/<reg_number>/` и форма поиска `/sertifikat/` работают как для сертификатов публикаций (`TLB-...`), так и для сертификатов курсов (`TLB-C-...`).

## Начальное заполнение и загрузка видео

```bash
.venv/Scripts/python.exe manage.py seed_course --videos-dir "D:\Магистратура\talban-course\out_web"
```

Команда идемпотентна: создаёт/обновляет базовый курс «Культура якутской речи и письма» (9 уроков + задание «Сорудах») и при наличии `--videos-dir` загружает `lesson_01.mp4` … `lesson_09.mp4` в `PrivateCourseVideoStorage`.
