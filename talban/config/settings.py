"""Настройки сайта «Талбан». Всё, что отличается на компьютере и на сервере, читается из файла .env."""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".env.yookassa.local", override=True)

DEFAULT_ADMIN_PASSWORD = "admin"
DEV_SECRET_KEY = "dev-only-insecure-key-change-me"


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "да"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


DEBUG = env_bool("DEBUG", False)

SECRET_KEY = os.getenv("SECRET_KEY", "").strip() or (DEV_SECRET_KEY if DEBUG else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Задайте SECRET_KEY в файле .env (при DEBUG=False он обязателен).")

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip() or "admin"
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip()

# Боевой режим со стандартным паролем админки — сайт не запустится.
if not DEBUG and ADMIN_PASSWORD == DEFAULT_ADMIN_PASSWORD:
    raise ImproperlyConfigured(
        "DEBUG=False, а пароль админки стандартный (admin). Задайте свой ADMIN_PASSWORD в .env."
    )

SITE_URL = os.getenv("SITE_URL", "http://localhost:3000").strip().rstrip("/")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# Отдавать /media/ самим Django. На сервере это делает Caddy, поэтому там выключено.
SERVE_MEDIA = env_bool("SERVE_MEDIA", DEBUG)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "django_ckeditor_5",
    "storages",
    "core",
    "articles",
    "column",
    "contests",
    "publications",
    "courses",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "core.throttle.LoginThrottleMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.UiLanguageMiddleware",
    "core.middleware.SecurityHeadersMiddleware",
    "core.middleware.PageViewMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(os.getenv("DB_PATH", "") or BASE_DIR / "db.sqlite3"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Язык админки. Язык интерфейса сайта (русский/саха) выбирает посетитель — см. core/i18n.py.
LANGUAGE_CODE = "ru"
LANGUAGES = [("ru", "Русский")]
TIME_ZONE = "Asia/Yakutsk"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}
WHITENOISE_MAX_AGE = 31536000 if not DEBUG else 0
# В готовом наборе редактора CKEditor есть ссылки на карты исходников, которых в пакете нет.
WHITENOISE_MANIFEST_STRICT = False

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "") or BASE_DIR / "media")
# Приватные загрузки конкурсных работ: вне /media/, чтобы не отдавались публично веб-сервером.
CONTEST_UPLOADS_ROOT = Path(os.getenv("CONTEST_UPLOADS_DIR", "") or BASE_DIR / "private_uploads")
MAX_CONTEST_WORK_UPLOAD = 100 * 1024 * 1024
CONTEST_S3_BUCKET = os.getenv("AWS_STORAGE_BUCKET_NAME", "").strip()
CONTEST_S3_ENDPOINT_URL = os.getenv("AWS_S3_ENDPOINT_URL", "").strip()
CONTEST_S3_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
CONTEST_S3_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
CONTEST_S3_ENABLED = any((
    CONTEST_S3_BUCKET,
    CONTEST_S3_ENDPOINT_URL,
    CONTEST_S3_ACCESS_KEY_ID,
    CONTEST_S3_SECRET_ACCESS_KEY,
))
if CONTEST_S3_ENABLED:
    missing_s3_settings = [
        name for name, value in (
            ("AWS_S3_ENDPOINT_URL", CONTEST_S3_ENDPOINT_URL),
            ("AWS_ACCESS_KEY_ID", CONTEST_S3_ACCESS_KEY_ID),
            ("AWS_SECRET_ACCESS_KEY", CONTEST_S3_SECRET_ACCESS_KEY),
        ) if not value
    ]
    if missing_s3_settings:
        raise ImproperlyConfigured(
            "Для S3-загрузок задайте в .env: " + ", ".join(missing_s3_settings)
        )

AWS_STORAGE_BUCKET_NAME = CONTEST_S3_BUCKET
AWS_S3_ENDPOINT_URL = CONTEST_S3_ENDPOINT_URL or None
AWS_ACCESS_KEY_ID = CONTEST_S3_ACCESS_KEY_ID or None
AWS_SECRET_ACCESS_KEY = CONTEST_S3_SECRET_ACCESS_KEY or None
AWS_S3_REGION_NAME = os.getenv("AWS_S3_REGION_NAME", "").strip() or "us-east-1"
AWS_S3_ADDRESSING_STYLE = os.getenv("AWS_S3_ADDRESSING_STYLE", "path").strip()
AWS_S3_SIGNATURE_VERSION = "s3v4"
# Keep certificate validation enabled while using the server's up-to-date CA bundle.
AWS_S3_VERIFY = os.getenv("AWS_S3_VERIFY", "").strip() or (
    "/etc/ssl/certs/ca-certificates.crt" if os.name == "posix" else None
)
AWS_DEFAULT_ACL = "private"
AWS_QUERYSTRING_AUTH = True
AWS_S3_FILE_OVERWRITE = False
CONTEST_POLICY_VERSION = "1.2"
CONTEST_POLICY_DATE = "11.12.2026"

PAYANYWAY_MNT_ID = os.getenv("PAYANYWAY_MNT_ID", "").strip()
PAYANYWAY_INTEGRITY_CODE = os.getenv("PAYANYWAY_INTEGRITY_CODE", "").strip()
PAYANYWAY_TEST_MODE = env_bool("PAYANYWAY_TEST_MODE", False)
PAYANYWAY_ENABLED = bool(PAYANYWAY_MNT_ID and PAYANYWAY_INTEGRITY_CODE)

# Explicit provider selection keeps the existing payment route live until the
# YooKassa account has passed a sandbox payment and webhook check.
PAYMENT_PROVIDER = os.getenv("PAYMENT_PROVIDER", "payanyway").strip().lower()
YOOKASSA_MODE = os.getenv("YOOKASSA_MODE", "test").strip().lower()
if YOOKASSA_MODE not in {"test", "live"}:
    raise ImproperlyConfigured("YOOKASSA_MODE must be test or live.")
YOOKASSA_SHOP_ID = os.getenv(
    f"YOOKASSA_{YOOKASSA_MODE.upper()}_SHOP_ID",
    os.getenv("YOOKASSA_SHOP_ID", ""),
).strip()
YOOKASSA_SECRET_KEY = os.getenv(
    f"YOOKASSA_{YOOKASSA_MODE.upper()}_SECRET_KEY",
    os.getenv("YOOKASSA_SECRET_KEY", ""),
).strip()
YOOKASSA_RETURN_URL = os.getenv(
    "YOOKASSA_RETURN_URL", f"{SITE_URL}/konkursy/yookassa/return/"
).strip()
YOOKASSA_PUBLICATION_RETURN_URL = os.getenv(
    "YOOKASSA_PUBLICATION_RETURN_URL", f"{SITE_URL}/publikaciya/yookassa/return/"
).strip()
YOOKASSA_API_URL = "https://api.yookassa.ru/v3"
YOOKASSA_ENABLED = bool(YOOKASSA_SHOP_ID and YOOKASSA_SECRET_KEY)
if PAYMENT_PROVIDER not in {"payanyway", "yookassa", "robokassa"}:
    raise ImproperlyConfigured("PAYMENT_PROVIDER must be payanyway, yookassa, or robokassa.")
if PAYMENT_PROVIDER == "yookassa" and not YOOKASSA_ENABLED:
    raise ImproperlyConfigured("PAYMENT_PROVIDER=yookassa requires YOOKASSA_SHOP_ID and YOOKASSA_SECRET_KEY.")

NALOG_INN = os.getenv("NALOG_INN", "").strip()
NALOG_PASSWORD = os.getenv("NALOG_PASSWORD", "").strip()
NALOG_ENABLED = bool(NALOG_INN and NALOG_PASSWORD)
NALOG_API_URL = "https://lknpd.nalog.ru/api/v1"
NALOG_RECEIPTS_ENABLED = env_bool("NALOG_RECEIPTS_ENABLED", False) and NALOG_ENABLED

ROBOKASSA_LOGIN = os.getenv("ROBOKASSA_LOGIN", "").strip()
ROBOKASSA_PASSWORD_1 = os.getenv("ROBOKASSA_PASSWORD_1", "").strip()
ROBOKASSA_PASSWORD_2 = os.getenv("ROBOKASSA_PASSWORD_2", "").strip()
ROBOKASSA_IS_TEST = env_bool("ROBOKASSA_IS_TEST", True)
ROBOKASSA_HASH_ALGO = os.getenv("ROBOKASSA_HASH_ALGO", "sha256").strip().lower() or "sha256"
ROBOKASSA_ENABLED = bool(ROBOKASSA_LOGIN and ROBOKASSA_PASSWORD_1 and ROBOKASSA_PASSWORD_2)

# Исходящая почта (для отправки грамот участникам из админки).
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "465"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "").strip()
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", EMAIL_PORT == 465)
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", not EMAIL_USE_SSL and EMAIL_PORT == 587)
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "").strip() or EMAIL_HOST_USER or "noreply@talban.ru"
EMAIL_TIMEOUT = 20
EMAIL_ENABLED = bool(EMAIL_HOST and EMAIL_HOST_USER and EMAIL_HOST_PASSWORD)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Безопасность: cookie недоступны из JS, на сервере — только по HTTPS.
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True  # редактор статей берёт токен из скрытого поля формы
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_CONTEST_WORK_UPLOAD + 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024

if not DEBUG:
    SESSION_COOKIE_SECURE = env_bool("COOKIE_SECURE", True)
    CSRF_COOKIE_SECURE = env_bool("COOKIE_SECURE", True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = int(os.getenv("HSTS_SECONDS", "31536000"))
    SECURE_SSL_REDIRECT = env_bool("SSL_REDIRECT", False)  # редирект на HTTPS делает Caddy

# Кэш: настройки сайта, надписи интерфейса, меню и счётчик неудачных входов в админку.
# На сервере — файловый: он общий для всех процессов gunicorn.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "talban"}
          if DEBUG else {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                         "LOCATION": Path(os.getenv("CACHE_DIR", "") or BASE_DIR / ".cache")}}

# Вход в админку: после LOGIN_ATTEMPT_LIMIT неудачных попыток с одного адреса — пауза LOGIN_ATTEMPT_WINDOW секунд.
LOGIN_ATTEMPT_LIMIT = int(os.getenv("LOGIN_ATTEMPT_LIMIT", "8"))
LOGIN_ATTEMPT_WINDOW = int(os.getenv("LOGIN_ATTEMPT_WINDOW", "900"))
# Сайт за Caddy: адрес посетителя берётся из заголовка X-Forwarded-For (Caddy подставляет его сам).
BEHIND_PROXY = env_bool("BEHIND_PROXY", False)

# --- Содержимое сайта -------------------------------------------------------------------------

ARTICLES_PER_PAGE = 12
SEARCH_MIN_LENGTH = 2
SEARCH_MAX_LENGTH = 80

# Загружаемые файлы: размеры в байтах.
MAX_IMAGE_UPLOAD = 15 * 1024 * 1024
MAX_AUDIO_UPLOAD = 60 * 1024 * 1024
MAX_PDF_UPLOAD = 30 * 1024 * 1024
# Картинки длиннее этой стороны уменьшаются при загрузке и импорте (в пикселях).
IMAGE_MAX_SIDE = 1600
IMAGE_WEBP_QUALITY = 82

# Боковая колонка: YouTube-каналы (последние видео обновляет команда fetch_channels) и Telegram.
# У канала с featured=True показываются ролики, выбранные в админке («Настройки сайта → Популярные видео»),
# у остальных — последние CHANNEL_VIDEOS роликов.
YOUTUBE_CHANNELS = (
    {"handle": "Jukeebil", "title": "Дьүкээбил", "featured": True},
    {"handle": "Sakha_etigen_tyla", "title": "Саха этигэн тыла"},
)
CHANNEL_VIDEOS = 4
FEATURED_VIDEOS = 6
# Рубрика, записи которой листаются каруселью на главной (адрес рубрики)
HOME_CAROUSEL_RUBRIC = "khappar"
HOME_CAROUSEL_SIZE = 8
# Запасной адрес: в админке («Настройки сайта → Канал в Telegram») можно указать другой.
TELEGRAM_CHANNEL = "https://t.me/sakhasuola"

# --- ИИ-помощник строго на якутском: 5 сценариев (блок в боковой колонке) ---
# Любой OpenAI-совместимый сервис. По умолчанию — бесплатная модель GLM-4-Flash от Zhipu AI (Китай).
# Ключ берётся на https://open.bigmodel.cn и вписывается в .env на сервере. Нет ключа — помощник скрыт.
AI_API_URL = os.getenv("AI_API_URL", "https://open.bigmodel.cn/api/paas/v4/chat/completions").strip()
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_MODEL = os.getenv("AI_MODEL", "glm-4-flash").strip()
AI_SERVICE_NAME = os.getenv("AI_SERVICE_NAME", "Zhipu AI, Китай").strip()
# Запасные сервисы: AI_API_URL_2 / AI_API_KEY_2 / AI_MODEL_2 (и _3). Когда у первого кончился бесплатный лимит
# или он не отвечает, сайт сам переходит к следующему. У каждого сервиса свой лимит — так их больше в сумме.
AI_PROVIDERS = [
    {"name": f"#{number}", "url": os.getenv(f"AI_API_URL{suffix}", "").strip() or (AI_API_URL if not suffix else ""),
     "key": os.getenv(f"AI_API_KEY{suffix}", "").strip(), "model": os.getenv(f"AI_MODEL{suffix}", "").strip() or AI_MODEL,
     "thinking": os.getenv(f"AI_THINKING{suffix}", "low").strip().lower()}
    for number, suffix in ((1, ""), (2, "_2"), (3, "_3"))
]
AI_PROVIDERS = [provider for provider in AI_PROVIDERS if provider["url"] and provider["key"]]
AI_ENABLED = bool(AI_PROVIDERS)
AI_MAX_INPUT = 800        # знаков в запросе
AI_MAX_TOKENS = 3000      # запасной предел длины ответа вместе с «размышлениями» (у сценариев свой, см. core/ai.py)
# «Размышления» модели: AI_THINKING=low (по умолчанию: качество лучше, ответ ~1000 токенов и ~8 секунд),
# off (в 5 раз дешевле и быстрее, но чаще путает «мы/вы»), high, или none (не передавать настройку —
# для сервисов, которые её не знают). Для запасных сервисов — AI_THINKING_2, AI_THINKING_3.
AI_TIMEOUT = 60           # секунд ждём ответа сервиса
AI_USER_LIMIT = int(os.getenv("AI_USER_LIMIT", "5"))      # запросов с одного адреса за AI_USER_WINDOW секунд
AI_USER_WINDOW = 600
AI_USER_DAILY = int(os.getenv("AI_USER_DAILY", "20"))     # запросов с одного адреса в сутки
AI_DAILY_LIMIT = int(os.getenv("AI_DAILY_LIMIT", "250"))  # запросов на весь сайт в сутки (по всем сервисам цепочки)

# --- Платные публикации авторов и DeepSeek API ------------------------------------------------
PUBLICATION_FEE_RUB = int(os.getenv("PUBLICATION_FEE_RUB", "1000"))
PUBLICATION_OFFER_VERSION = "1.0"
PUBLICATION_MAX_UPLOAD = 15 * 1024 * 1024
PUBLICATION_MAX_AI_CALLS = 3

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_API_URL = os.getenv("DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions").strip()
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip()
DEEPSEEK_TIMEOUT = int(os.getenv("DEEPSEEK_TIMEOUT", "60"))
DEEPSEEK_MAX_INPUT_CHARS = int(os.getenv("DEEPSEEK_MAX_INPUT_CHARS", "24000"))
DEEPSEEK_PROVIDERS = (
    [{"name": "deepseek", "url": DEEPSEEK_API_URL, "key": DEEPSEEK_API_KEY, "model": DEEPSEEK_MODEL}]
    if DEEPSEEK_API_KEY
    else []
) + list(AI_PROVIDERS)
DEEPSEEK_ENABLED = bool(DEEPSEEK_PROVIDERS)

# --- Визуальный редактор статей в админке (CKEditor 5) ----------------------------------------

CKEDITOR_5_FILE_UPLOAD_PERMISSION = "staff"
CKEDITOR_5_FILE_STORAGE = "articles.storage.EditorImageStorage"
CKEDITOR_5_MAX_FILE_SIZE = 15  # МБ
# Старые статьи содержат аудио, видео, стихи (<pre>) и мелкие заголовки. Без этого списка редактор молча
# выбросил бы их при первом же пересохранении. Опасное всё равно вычищается на сервере (core/html.py).
EDITOR_KEPT_TAGS = "/^(audio|video|pre|div|span|figcaption|sub|sup|u|s)$/"
CKEDITOR_5_CONFIGS = {
    "default": {
        "language": "ru",
        # Лишние модули сборки: Markdown и FullPage меняют формат данных, MediaEmbed и CodeBlock портят видео и стихи.
        "removePlugins": ["Markdown", "FullPage", "MediaEmbed", "CodeBlock", "HtmlEmbed", "Title"],
        "toolbar": {
            "items": [
                "heading", "|", "bold", "italic", "link", "|",
                "bulletedList", "numberedList", "blockQuote", "|",
                "imageUpload", "insertTable", "specialCharacters", "|", "undo", "redo",
            ],
        },
        "heading": {
            "options": [
                {"model": "paragraph", "title": "Обычный текст", "class": "ck-heading_paragraph"},
                {"model": "heading2", "view": "h2", "title": "Заголовок", "class": "ck-heading_heading2"},
                {"model": "heading3", "view": "h3", "title": "Подзаголовок", "class": "ck-heading_heading3"},
                {"model": "heading4", "view": "h4", "title": "Мелкий подзаголовок", "class": "ck-heading_heading4"},
                {"model": "heading5", "view": "h5", "title": "Подпись", "class": "ck-heading_heading5"},
            ],
        },
        "image": {"toolbar": ["imageTextAlternative", "toggleImageCaption"]},
        "list": {"properties": {"styles": False, "startIndex": True, "reversed": False}},
        "table": {"contentToolbar": ["tableColumn", "tableRow", "mergeTableCells"]},
        "htmlSupport": {"allow": [{"name": EDITOR_KEPT_TAGS, "attributes": True, "classes": True}]},
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "articles": {"handlers": ["console"], "level": "INFO"},
        "core": {"handlers": ["console"], "level": "INFO"},
        "contests": {"handlers": ["console"], "level": "INFO"},
        "publications": {"handlers": ["console"], "level": "INFO"},
    },
}
