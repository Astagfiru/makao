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
SETUP_ARGS=""
if [ ! -f .env ]; then
  # Первая установка: база приехала с компьютера, где пароль администратора был «admin», — заменяем его.
  SETUP_ARGS="--reset-admin-password"
  cp deploy/env.server.example .env
  KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(50))")
  PASS=$(python3 -c "import secrets; print(secrets.token_urlsafe(14))")
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$KEY|; s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=$PASS|" .env
  chmod 600 .env
  echo "   Пароль администратора admin (сохраните!): $PASS"
fi

echo "3/5 База, надписи, статика"
mkdir -p media .cache
chown -R talban:talban "$APP"
sudo -u talban .venv/bin/python manage.py setup $SETUP_ARGS
sudo -u talban .venv/bin/python manage.py collectstatic --noinput -v 0
sudo -u talban .venv/bin/python manage.py check --deploy --fail-level ERROR

echo "4/5 Служба сайта"
cp deploy/talban.service /etc/systemd/system/talban.service
systemctl daemon-reload
systemctl enable talban >/dev/null 2>&1
systemctl restart talban

echo "5/5 Caddy"
if ! cmp -s deploy/Caddyfile /etc/caddy/Caddyfile; then
  cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.bak-$(date +%F-%H%M)"
  cp deploy/Caddyfile /etc/caddy/Caddyfile
  caddy validate --config /etc/caddy/Caddyfile >/dev/null
  systemctl reload caddy
fi

sleep 2
systemctl is-active --quiet talban && echo "Готово: сайт работает." || { echo "ОШИБКА: служба не запустилась"; journalctl -u talban -n 30 --no-pager; exit 1; }
