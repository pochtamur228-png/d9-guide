#!/usr/bin/env bash
# Резервная копия базы FINTRACK. Запуск из папки fintrack/: ./deploy/backup.sh
# По расписанию (cron, каждый день в 03:17): 17 3 * * * cd /home/ubuntu/d9-guide/fintrack && ./deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
KEEP_DAYS="${KEEP_DAYS:-14}"
mkdir -p backups
chmod 700 backups
name="backups/fintrack-$(date +%Y%m%d-%H%M%S).dump"
docker compose exec -T db pg_dump -U fintrack -d fintrack --format=custom > "$name.tmp"
# проверка: архив читается и в нём есть таблица операций
docker compose exec -T db pg_restore --list < "$name.tmp" | grep -q "TABLE DATA public transactions"
mv "$name.tmp" "$name"
chmod 600 "$name"
find backups -name 'fintrack-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "OK: $name ($(du -h "$name" | cut -f1))"
