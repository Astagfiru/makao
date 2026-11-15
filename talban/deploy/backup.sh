#!/usr/bin/env bash
# Резервная копия сайта С СЕРВЕРА на ваш компьютер (Git Bash, из папки talban):
#
#   bash deploy/backup.sh          — только база (все тексты, рубрики, настройки) — секунды
#   bash deploy/backup.sh --media  — база и все загруженные файлы (фото, аудио) — минуты
#
# Копии складываются в talban/backups/ с датой в имени. Делайте копию хотя бы раз в месяц.
set -euo pipefail

SERVER="${TALBAN_SERVER:-talban}"
APP=/srv/talban
STAMP=$(date +%F-%H%M)
cd "$(dirname "$0")/.."
mkdir -p backups

echo "== База"
# .backup делает целую копию, даже если в эту секунду редактор сохраняет материал
ssh "$SERVER" "cd $APP && .venv/bin/python -c \"import sqlite3; s=sqlite3.connect('db.sqlite3'); d=sqlite3.connect('/tmp/talban-backup.sqlite3'); s.backup(d); d.close(); s.close()\" && cat /tmp/talban-backup.sqlite3 && rm /tmp/talban-backup.sqlite3" > "backups/db-$STAMP.sqlite3"
echo "   backups/db-$STAMP.sqlite3"

if [ "${1:-}" = "--media" ]; then
  echo "== Файлы материалов"
  ssh "$SERVER" "tar -c -C $APP --exclude=media/thumbs media" > "backups/media-$STAMP.tar"
  echo "   backups/media-$STAMP.tar"
fi
