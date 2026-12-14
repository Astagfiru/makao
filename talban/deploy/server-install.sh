#!/usr/bin/env bash
# Выполняется НА СЕРВЕРЕ от root (его запускает deploy/deploy.sh с вашего компьютера).
# Код сайта к этому моменту уже лежит в /srv/talban. Скрипт можно запускать повторно:
# он ставит недостающее, обновляет пакеты и базу и перезапускает сайт.
set -euo pipefail

APP=/srv/talban
cd "$APP"

echo "1/5 Пользователь и окружение Python"
id talban >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin talban
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "2/5 Настройки"
if [ ! -f .env ]; then
  cp deploy/env.server.example .env
  KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(50))")
  PASS=$(python3 -c "import secrets; print(secrets.token_urlsafe(14))")
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$KEY|; s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=$PASS|" .env
  echo "   Пароль администратора admin (сохраните!): $PASS"
fi

echo "3/5 База, надписи, статика"
mkdir -p media .cache private_uploads
chown -R talban:talban "$APP"
# Папки и файлы материалов должен читать Caddy, а настройки, базу и работы участников — только сам сайт:
# в базе лежат хэши паролей и сеансы входа в админку.
chmod 755 "$APP"
find media -type d -exec chmod 755 {} +
find media -type f -exec chmod 644 {} +
chmod 700 private_uploads
chmod 600 .env
[ -f db.sqlite3 ] && chmod 600 db.sqlite3
# setup сам заменит пароль администратора «admin» (он приезжает в базе с компьютера) на пароль из .env
sudo -u talban .venv/bin/python manage.py setup
chmod 600 db.sqlite3
sudo -u talban .venv/bin/python manage.py collectstatic --noinput -v 0
sudo -u talban .venv/bin/python manage.py warm_thumbs
sudo -u talban .venv/bin/python manage.py check --deploy --fail-level ERROR

echo "4/5 Служба сайта"
cp deploy/talban.service deploy/talban-channels.service deploy/talban-channels.timer deploy/talban-cleanup.service deploy/talban-cleanup.timer deploy/talban-moy-nalog-receipts.service deploy/talban-moy-nalog-receipts.timer deploy/talban-award-packages.service deploy/talban-award-packages.timer deploy/talban-article-submissions.service deploy/talban-article-submissions.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable talban >/dev/null 2>&1
systemctl restart talban
# Видео YouTube-каналов для боковой колонки: сейчас и дальше раз в 6 часов
systemctl enable --now talban-channels.timer >/dev/null 2>&1
systemctl start talban-channels.service || echo "   Видео каналов пока не обновились — попробую по расписанию."
# Очистка неоплаченных черновиков конкурсных заявок старше 24 часов
systemctl enable --now talban-cleanup.timer >/dev/null 2>&1
systemctl enable --now talban-moy-nalog-receipts.timer >/dev/null 2>&1
systemctl enable --now talban-award-packages.timer >/dev/null 2>&1
systemctl enable --now talban-article-submissions.timer >/dev/null 2>&1

echo "5/5 Caddy"
if ! cmp -s deploy/Caddyfile /etc/caddy/Caddyfile; then
  # Сначала проверяем новый файл, и только исправный кладём на место старого
  caddy validate --adapter caddyfile --config deploy/Caddyfile >/dev/null
  cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.bak-$(date +%F-%H%M)"
  cp deploy/Caddyfile /etc/caddy/Caddyfile
  chmod 644 /etc/caddy/Caddyfile
  systemctl reload caddy
fi

sleep 2
if systemctl is-active --quiet talban; then
  echo "Готово: сайт работает."
else
  echo "ОШИБКА: служба не запустилась"
  journalctl -u talban -n 30 --no-pager
  exit 1
fi
