#!/usr/bin/env bash
# Восстановление из копии: ./deploy/restore.sh backups/fintrack-YYYYMMDD-HHMMSS.dump
# ВНИМАНИЕ: текущие данные в базе будут заменены данными из копии.
set -euo pipefail
cd "$(dirname "$0")/.."
file="${1:?укажите файл копии}"
[ -f "$file" ] || { echo "Нет файла $file"; exit 1; }
read -r -p "Заменить текущие данные копией $file? Напишите ДА: " ok
[ "$ok" = "ДА" ] || { echo "Отменено"; exit 1; }
docker compose stop backend worker
docker compose exec -T db psql -U fintrack -d postgres -c "DROP DATABASE IF EXISTS fintrack WITH (FORCE);" \
  -c "CREATE DATABASE fintrack OWNER fintrack;"
docker compose exec -T db pg_restore -U fintrack -d fintrack --no-owner < "$file"
docker compose start backend worker
echo "Восстановлено из $file"
