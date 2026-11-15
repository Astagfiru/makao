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
# Копия снимается средствами SQLite — она целая, даже если в эту секунду редактор сохраняет материал.
# Временный файл на сервере создаётся со случайным именем, виден только root и удаляется в любом случае.
ssh "$SERVER" "umask 077; T=\$(mktemp); trap 'rm -f \"\$T\"' EXIT; $APP/.venv/bin/python - \"$APP/db.sqlite3\" \"\$T\" <<'PY' && cat \"\$T\"
import sqlite3, sys
source = sqlite3.connect(sys.argv[1])
target = sqlite3.connect(sys.argv[2])
source.backup(target)
target.close()
source.close()
PY" > "backups/db-$STAMP.sqlite3"
if [ ! -s "backups/db-$STAMP.sqlite3" ]; then
  echo "ОШИБКА: копия базы пустая"
  rm -f "backups/db-$STAMP.sqlite3"
  exit 1
fi
echo "   backups/db-$STAMP.sqlite3"

if [ "${1:-}" = "--media" ]; then
  echo "== Файлы материалов"
  ssh "$SERVER" "tar -c -C $APP --exclude=media/thumbs media" > "backups/media-$STAMP.tar"
  echo "   backups/media-$STAMP.tar"
fi
