#!/usr/bin/env bash
# Выкладка сайта на сервер С ВАШЕГО КОМПЬЮТЕРА (Git Bash, из папки talban):
#
#   bash deploy/deploy.sh               — обновить код сайта (база и файлы на сервере не трогаются)
#   bash deploy/deploy.sh --with-data   — ПЕРВАЯ выкладка: ещё и отправить базу и папку media с компьютера
#
# Отправляется только то, что закоммичено в git (git commit). «talban» в командах ssh — это короткое
# имя сервера из файла C:\Users\<вы>\.ssh\config.
set -euo pipefail

SERVER="${TALBAN_SERVER:-talban}"
APP=/srv/talban
cd "$(dirname "$0")/.."

if [ -n "$(git status --porcelain -- .)" ]; then
  echo "Есть незакоммиченные правки в папке talban — сначала git commit, иначе они не попадут на сервер."
  exit 1
fi

echo "== Код → сервер"
ssh "$SERVER" "mkdir -p $APP"
git archive --format=tar HEAD . | ssh "$SERVER" "tar -x -C $APP"

if [ "${1:-}" = "--with-data" ]; then
  if ssh "$SERVER" "test -f $APP/db.sqlite3"; then
    echo "На сервере уже есть база. Чтобы не затереть работу редактора, --with-data остановлен."
    echo "Если базу действительно нужно заменить — сначала сделайте копию: bash deploy/backup.sh"
    exit 1
  fi
  echo "== База и файлы материалов → сервер (несколько минут)"
  tar -c db.sqlite3 | ssh "$SERVER" "tar -x -C $APP"
  tar -c --exclude=media/thumbs media | ssh "$SERVER" "tar -x -C $APP"
fi

echo "== Установка и перезапуск на сервере"
ssh "$SERVER" "bash $APP/deploy/server-install.sh"
