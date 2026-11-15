# Выкладка «Талбана» на сервер

Схема: посетитель → **Caddy** (HTTPS, сертификат бесплатно и автоматически) → **gunicorn** (Django) → SQLite.
gunicorn работает как служба **systemd**: стартует вместе с сервером и перезапускается при сбое.

Сервер — VPS Reg.ru (Ubuntu 24.04) с доменом `talban.ru`. С компьютера к нему подключаются командой
`ssh talban` (короткое имя и порт записаны в файле `C:\Users\<вы>\.ssh\config`).

Все команды ниже выполняются в **Git Bash** из папки `talban`.

## Первая выкладка

```bash
bash deploy/deploy.sh --with-data
```

Что произойдёт:

1. Код сайта (то, что закоммичено в git) отправится в `/srv/talban`.
2. Отправятся база `db.sqlite3` и папка `media` с фото и аудио (около 380 МБ — несколько минут).
3. На сервере создадутся пользователь `talban`, окружение Python, файл `.env` со случайными
   секретным ключом и **паролем администратора — он один раз покажется на экране, сохраните его**.
4. Запустится служба `talban`, Caddy начнёт отдавать новый сайт.

После этого создайте учётную запись редактора:

```bash
ssh talban "cd /srv/talban && sudo -u talban .venv/bin/python manage.py add_editor angelina"
```

Пароль редактора тоже покажется один раз.

## Обновление сайта

Поправили код, сделали `git commit` — и:

```bash
bash deploy/deploy.sh
```

База и файлы на сервере при этом не трогаются. Флаг `--with-data` второй раз не сработает: скрипт увидит
базу на сервере и остановится, чтобы не затереть работу редактора.

## Резервные копии

```bash
bash deploy/backup.sh            # база: все тексты, рубрики, настройки
bash deploy/backup.sh --media    # база и все фото/аудио
```

Копии складываются в `talban/backups/` с датой в имени. Делайте копию базы хотя бы раз в месяц
и перед каждым обновлением сайта.

Восстановить базу из копии:

```bash
scp backups/db-2026-12-01-1200.sqlite3 talban:/srv/talban/db.sqlite3
ssh talban "chown talban:talban /srv/talban/db.sqlite3 && systemctl restart talban"
```

## Полезное

| Что | Команда |
|---|---|
| Работает ли сайт | `ssh talban "systemctl status talban --no-pager"` |
| Журнал ошибок сайта | `ssh talban "journalctl -u talban -n 100 --no-pager"` |
| Журнал Caddy | `ssh talban "journalctl -u caddy -n 100 --no-pager"` |
| Перезапустить сайт | `ssh talban "systemctl restart talban"` |
| Сменить пароль | `ssh -t talban "cd /srv/talban && sudo -u talban .venv/bin/python manage.py changepassword admin"` |
| Свободное место | `ssh talban "df -h /"` |

## Если сайт не запускается

- В журнале `DEBUG=False, а у пользователя (...) пароль по умолчанию` — это защита. Смените пароль командой
  из таблицы выше и перезапустите сайт.
- `DisallowedHost` — добавьте домен в `ALLOWED_HOSTS` и `CSRF_TRUSTED_ORIGINS` в `/srv/talban/.env`.
- Нет HTTPS — проверьте, что A-записи домена указывают на IP сервера и что порты 80 и 443 открыты.
- После 8 неверных паролей подряд вход в админку закрывается на 15 минут для этого адреса — подождите.

## Где что лежит на сервере

| Путь | Что это |
|---|---|
| `/srv/talban` | код сайта |
| `/srv/talban/db.sqlite3` | база данных — главное, что нужно копировать |
| `/srv/talban/media` | фото и аудио материалов |
| `/srv/talban/.env` | настройки и секреты (в git не попадает) |
| `/etc/caddy/Caddyfile` | настройки Caddy |
| `/etc/systemd/system/talban.service` | служба сайта |
