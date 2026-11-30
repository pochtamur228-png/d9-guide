#!/usr/bin/env bash
# Резервная копия базы FINTRACK. Запуск из папки fintrack/: ./deploy/backup.sh
# По расписанию (cron, каждый день в 03:17): 17 3 * * * cd /home/ubuntu/d9-guide/fintrack && ./deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
KEEP_DAYS="${KEEP_DAYS:-14}"
mkdir -p backups
chmod 700 backups
name="backups/fintrack-$(date +%Y%m%d-%H%M%S).dump"
trap 'rm -f "$name.tmp"' EXIT  # при любой ошибке не оставляем недописанный файл
docker compose exec -T db pg_dump -U fintrack -d fintrack --format=custom > "$name.tmp"
# проверка: архив читается и в нём есть данные операций.
# Список читаем целиком (не grep -q): ранний выход grep обрывал pg_restore, и pipefail ронял бэкап.
listing="$(docker compose exec -T db pg_restore --list < "$name.tmp")"
case "$listing" in
	*"TABLE DATA public transactions"*) ;;
	*) echo "Ошибка: в копии нет данных операций" >&2; exit 1 ;;
esac
mv "$name.tmp" "$name"
trap - EXIT
chmod 600 "$name"
find backups -name 'fintrack-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "OK: $name ($(du -h "$name" | cut -f1))"
