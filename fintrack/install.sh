#!/usr/bin/env bash
# FINTRACK: мастер установки на сервер. Запуск: cd ~/d9-guide/fintrack && ./install.sh
#
# Спросит домен, токен бота и ваш Telegram ID. Пароли и секреты создаст сам, запустит
# PostgreSQL + API + уведомления + HTTPS, подключит бота и включит ежедневные бэкапы.
# Повторный запуск безопасен: существующие пароли и секреты сохраняются.
#
# Для автоматизации и тестов значения можно передать переменными:
#   INSTALL_DOMAIN, INSTALL_BOT_TOKEN, INSTALL_OWNER_ID, INSTALL_DUCKDNS_TOKEN, INSTALL_YES=1
#   (только для проверки установщика: INSTALL_SKIP_TELEGRAM=1, INSTALL_NO_BUILD=1)
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
ENV_FILE="$DIR/.env"

if [ -t 1 ]; then
	B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; N=$'\e[0m'
else
	B=""; G=""; Y=""; R=""; N=""
fi
say() { printf '%s\n' "$*"; }
ok() { printf '%s✓%s %s\n' "$G" "$N" "$*"; }
warn() { printf '%s!%s %s\n' "$Y" "$N" "$*"; }
die() { printf '%s✗ %s%s\n' "$R" "$*" "$N" >&2; exit 1; }
step() { printf '\n%s== %s ==%s\n' "$B" "$*" "$N"; }

ask() {  # ask VAR "Вопрос" [скрыть=1]
	local var="$1" prompt="$2" hide="${3:-}" val=""
	if [ -n "${!var:-}" ]; then return 0; fi
	[ "${INSTALL_YES:-}" = "1" ] && die "Не задано значение: $var"
	if [ -n "$hide" ]; then
		read -r -s -p "$prompt: " val; echo
	else
		read -r -p "$prompt: " val
	fi
	printf -v "$var" '%s' "$(printf '%s' "$val" | tr -d '[:space:]')"
}

confirm() {  # confirm "Вопрос" → 0 да / 1 нет; по умолчанию «да»
	[ "${INSTALL_YES:-}" = "1" ] && return 0
	local a
	read -r -p "$1 [Д/н]: " a
	case "${a,,}" in н|n|нет|no) return 1 ;; *) return 0 ;; esac
}

rand_hex() { openssl rand -hex "$1" 2>/dev/null || python3 -c "import secrets;print(secrets.token_hex($1))"; }

env_get() { [ -f "$ENV_FILE" ] && sed -n "s/^$1=//p" "$ENV_FILE" | tail -1 || true; }

say "${B}FINTRACK — установка${N}"

# ------------------------------------------------------------------ Docker
step "Проверка Docker"
command -v docker >/dev/null || die "Docker не установлен. Установка: curl -fsSL https://get.docker.com | sudo sh"
if ! docker info >/dev/null 2>&1; then
	if id -nG | grep -qw docker || ! getent group docker | grep -qw "$(id -un)"; then
		die "Нет доступа к Docker. Выполните: sudo usermod -aG docker \$USER, выйдите из SSH и зайдите снова."
	fi
	warn "Группа docker ещё не применилась к этой сессии, перезапускаю установку с ней"
	exec sg docker -c "$(printf '%q ' "$0" "$@")"
fi
docker compose version >/dev/null 2>&1 || die "Нет docker compose (плагин). Переустановите Docker: curl -fsSL https://get.docker.com | sudo sh"
ok "Docker $(docker --version | awk '{print $3}' | tr -d ,)"

# ------------------------------------------------------------------ существующие настройки
DOMAIN="${INSTALL_DOMAIN:-}"
BOT_TOKEN="${INSTALL_BOT_TOKEN:-}"
OWNER_ID="${INSTALL_OWNER_ID:-}"
DUCKDNS_TOKEN="${INSTALL_DUCKDNS_TOKEN:-}"
if [ -f "$ENV_FILE" ]; then
	step "Найдены прежние настройки"
	say "Домен: $(env_get FINTRACK_DOMAIN), Telegram ID: $(env_get FINTRACK_OWNER_TELEGRAM_ID)"
	if confirm "Оставить домен, бота и ID как есть?"; then
		DOMAIN="${DOMAIN:-$(env_get FINTRACK_DOMAIN)}"
		BOT_TOKEN="${BOT_TOKEN:-$(env_get FINTRACK_BOT_TOKEN)}"
		OWNER_ID="${OWNER_ID:-$(env_get FINTRACK_OWNER_TELEGRAM_ID)}"
	fi
fi

# ------------------------------------------------------------------ вопросы
step "Настройки"
ask DOMAIN "Домен сервера (например, myfintrack.duckdns.org)"
DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN%%/*}"; DOMAIN="${DOMAIN,,}"
[[ "$DOMAIN" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ || "$DOMAIN" == "localhost" ]] \
	|| die "Неверный домен: $DOMAIN"

ask BOT_TOKEN "Токен бота от @BotFather (ввод скрыт)" 1
[[ "$BOT_TOKEN" =~ ^[0-9]{6,}:[A-Za-z0-9_-]{30,}$ ]] || die "Это не похоже на токен бота (формат 123456789:AA...)"

ask OWNER_ID "Ваш Telegram ID (число от @userinfobot)"
[[ "$OWNER_ID" =~ ^[0-9]{3,15}$ ]] || die "Telegram ID — это число, например 123456789"

if [[ "$DOMAIN" == *.duckdns.org && -z "$DUCKDNS_TOKEN" && "${INSTALL_YES:-}" != "1" ]]; then
	say "DuckDNS: если вставить token со страницы duckdns.org, IP сервера пропишется сам."
	ask DUCKDNS_TOKEN "DuckDNS token (Enter — пропустить, если IP уже вписан вручную)" 1 || true
fi

# ------------------------------------------------------------------ бот
step "Проверка бота"
BOT_USERNAME=""
if [ "${INSTALL_SKIP_TELEGRAM:-}" = "1" ]; then
	warn "Проверка Telegram пропущена (INSTALL_SKIP_TELEGRAM=1)"
else
	me="$(curl -s --max-time 15 "https://api.telegram.org/bot${BOT_TOKEN}/getMe" || true)"
	if [[ "$me" == *'"ok":true'* ]]; then
		BOT_USERNAME="$(printf '%s' "$me" | grep -o '"username":"[^"]*"' | head -1 | cut -d'"' -f4)"
		ok "Бот найден: @$BOT_USERNAME"
	elif [[ "$me" == *'"error_code":401'* ]]; then
		die "Telegram не принял токен. Скопируйте его из @BotFather заново (/mybots → бот → API Token)."
	else
		warn "Не удалось связаться с Telegram (сеть?). Продолжаю, бота проверим в конце."
	fi
fi

# ------------------------------------------------------------------ домен → IP
step "Домен и IP"
PUBLIC_IP="$(curl -s --max-time 10 https://api.ipify.org || true)"
[ -n "$PUBLIC_IP" ] && ok "IP сервера: $PUBLIC_IP" || warn "Не удалось узнать внешний IP"

if [ -n "$DUCKDNS_TOKEN" ] && [[ "$DOMAIN" == *.duckdns.org ]]; then
	sub="${DOMAIN%.duckdns.org}"
	res="$(curl -s --max-time 15 "https://www.duckdns.org/update?domains=${sub}&token=${DUCKDNS_TOKEN}&ip=" || true)"
	if [ "$res" = "OK" ]; then
		ok "DuckDNS: $DOMAIN → этот сервер"
		umask 077
		printf 'DOMAINS=%s\nTOKEN=%s\n' "$sub" "$DUCKDNS_TOKEN" > "$HOME/.fintrack-duckdns"
		umask 022
		command -v crontab >/dev/null || die "Нет cron. Установите: sudo apt-get install -y cron"
		# раз в 30 минут подтверждаем IP (если Oracle его сменит)
		( crontab -l 2>/dev/null | grep -v 'fintrack-duckdns' || true
		  echo "*/30 * * * * . \$HOME/.fintrack-duckdns && curl -s \"https://www.duckdns.org/update?domains=\$DOMAINS&token=\$TOKEN&ip=\" >/dev/null # fintrack-duckdns"
		) | crontab -
	else
		warn "DuckDNS не принял token (ответ: ${res:-нет}). Впишите IP на duckdns.org вручную."
	fi
fi

if [ "$DOMAIN" != "localhost" ] && [ -n "$PUBLIC_IP" ]; then
	for i in $(seq 1 12); do
		resolved="$(dig +short "$DOMAIN" A @1.1.1.1 2>/dev/null | tail -1 || getent hosts "$DOMAIN" | awk '{print $1}')"
		[ "$resolved" = "$PUBLIC_IP" ] && break
		[ "$i" = 1 ] && say "Жду, пока домен начнёт указывать на сервер (до 2 минут)..."
		sleep 10
	done
	if [ "$resolved" = "$PUBLIC_IP" ]; then
		ok "$DOMAIN → $PUBLIC_IP"
	else
		warn "$DOMAIN указывает на «${resolved:-ничего}», а сервер — $PUBLIC_IP."
		warn "Пока это так, HTTPS-сертификат не выдадут. Исправьте IP на duckdns.org."
		confirm "Всё равно продолжить?" || exit 1
	fi
fi

# ------------------------------------------------------------------ .env
step "Секреты"
PG_PASS="$(env_get POSTGRES_PASSWORD)"
[ -z "$PG_PASS" ] || [ "$PG_PASS" = "CHANGE_ME" ] && PG_PASS="$(rand_hex 24)"
WH_PATH="$(env_get FINTRACK_WEBHOOK_PATH_SECRET)"; [ ${#WH_PATH} -ge 32 ] || WH_PATH="$(rand_hex 32)"
WH_HDR="$(env_get FINTRACK_WEBHOOK_HEADER_SECRET)"; [ ${#WH_HDR} -ge 32 ] || WH_HDR="$(rand_hex 32)"

if [ -f "$ENV_FILE" ]; then
	cp -p "$ENV_FILE" "$ENV_FILE.bak.$(date +%Y%m%d-%H%M%S)"
fi
umask 077
cat > "$ENV_FILE.tmp" <<EOF
# Создано install.sh $(date -Is). Секреты — не публиковать.
FINTRACK_ENV=production
POSTGRES_PASSWORD=$PG_PASS
FINTRACK_DOMAIN=$DOMAIN
FINTRACK_PUBLIC_URL=https://$DOMAIN
FINTRACK_BOT_TOKEN=$BOT_TOKEN
FINTRACK_OWNER_TELEGRAM_ID=$OWNER_ID
FINTRACK_WEBHOOK_PATH_SECRET=$WH_PATH
FINTRACK_WEBHOOK_HEADER_SECRET=$WH_HDR
FINTRACK_TIMEZONE=Asia/Almaty
FINTRACK_BASE_CURRENCY=KZT
EOF
mv "$ENV_FILE.tmp" "$ENV_FILE"
umask 022
ok ".env записан (доступ только владельцу файла), пароли сохранены"

# ------------------------------------------------------------------ запуск
step "Запуск (первый раз сборка занимает 3–5 минут)"
mkdir -p frontend/dist
if [ "${INSTALL_NO_BUILD:-}" = "1" ]; then docker compose up -d --no-build; else docker compose up -d --build; fi
ok "Контейнеры запущены"

step "Проверка HTTPS"
CURL_K=""; [ "$DOMAIN" = "localhost" ] && CURL_K="-k"
up=""
for i in $(seq 1 36); do
	if curl -sf $CURL_K --max-time 5 "https://$DOMAIN/healthz" | grep -q '"ok":true'; then up=1; break; fi
	sleep 5
done
if [ -n "$up" ]; then
	ok "https://$DOMAIN работает"
else
	warn "https://$DOMAIN пока не отвечает. Частые причины:"
	warn "  • порты 80/443 не открыты в Oracle: Networking → Security Lists → Ingress Rules"
	warn "  • домен не указывает на сервер; логи: docker compose logs caddy"
	die "Исправьте и запустите ./install.sh ещё раз (настройки сохранятся)."
fi

# ------------------------------------------------------------------ бот
step "Подключение бота"
if [ "${INSTALL_SKIP_TELEGRAM:-}" = "1" ]; then
	warn "Пропущено (INSTALL_SKIP_TELEGRAM=1)"
elif docker compose exec -T backend python -m app.bot.setup; then
	ok "Вебхук, команды и кнопка меню настроены"
else
	warn "Бот не настроился. Повтор: docker compose exec backend python -m app.bot.setup"
fi

# ------------------------------------------------------------------ бэкапы
step "Ежедневные резервные копии"
mkdir -p backups && chmod 700 backups
command -v crontab >/dev/null || die "Нет cron. Установите: sudo apt-get install -y cron и запустите ./install.sh снова"
( crontab -l 2>/dev/null | grep -v 'deploy/backup.sh' || true
  echo "17 3 * * * cd $DIR && ./deploy/backup.sh >> backups/backup.log 2>&1"
) | crontab -
if ./deploy/backup.sh >/dev/null 2>&1; then
	ok "Бэкап каждый день в 03:17, хранятся 14 дней (папка backups/). Первая копия уже сделана."
else
	warn "Пробный бэкап не удался: проверьте ./deploy/backup.sh"
fi

say ""
say "${G}${B}Готово!${N}"
if [ -n "$BOT_USERNAME" ]; then
	say "Откройте https://t.me/$BOT_USERNAME и нажмите «Запустить» (/start)."
else
	say "Откройте своего бота в Telegram и отправьте /start."
fi
say "Проверка: напишите боту «такси 1500»."
say "Обновление в будущем: cd ~/d9-guide && git pull && cd fintrack && ./install.sh"
