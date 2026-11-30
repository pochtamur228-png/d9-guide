#!/bin/bash
# FINTRACK: подготовка нового сервера Oracle Cloud (Ubuntu 22.04 / 24.04).
#
# Куда вставить: Create instance → Show advanced options → Management →
#   Initialization script → «Paste cloud-init script» → вставить этот файл целиком.
#
# Что делает (один раз, при первом запуске сервера, 3–7 минут):
#   1. открывает порты 80 и 443 во внутреннем файрволе Ubuntu (в образах Oracle они закрыты);
#   2. включает swap, если памяти меньше 2 ГБ;
#   3. ставит Docker;
#   4. скачивает FINTRACK в /home/ubuntu/d9-guide.
# Секретов здесь нет и не должно быть: их спросит ./install.sh.
#
# Ход работы: /var/log/fintrack-init.log. Готово, когда появится файл /home/ubuntu/FINTRACK_READY.

REPO="https://github.com/pochtamur228-png/d9-guide.git"
BRANCH="claude/fintrack-master-plan-ba0iak"
USER_NAME="ubuntu"
HOME_DIR="/home/${USER_NAME}"

exec > >(tee -a /var/log/fintrack-init.log) 2>&1
set -u
echo "=== FINTRACK init $(date -Is) ==="

retry() {  # сеть в первые минуты жизни сервера бывает нестабильной
	local n=0
	until "$@"; do
		n=$((n + 1))
		[ "$n" -ge 5 ] && { echo "!!! не удалось: $*"; return 1; }
		sleep $((n * 10))
	done
}

# 1. Порты 80/443: правила ставим перед итоговым REJECT в цепочке INPUT
open_port() {
	local port="$1"
	if iptables -C INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null; then
		return 0
	fi
	local pos
	pos=$(iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')
	if [ -n "$pos" ]; then
		iptables -I INPUT "$pos" -p tcp -m state --state NEW --dport "$port" -j ACCEPT
	else
		iptables -A INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT
	fi
}
open_port 80
open_port 443
if command -v netfilter-persistent >/dev/null; then
	netfilter-persistent save
else
	mkdir -p /etc/iptables && iptables-save > /etc/iptables/rules.v4
fi
echo "--- порты 80/443 открыты"

# 2. Swap на маленьких серверах (E2.1.Micro — 1 ГБ)
mem_mb=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
if [ "$mem_mb" -lt 2000 ] && ! swapon --show | grep -q /swapfile; then
	fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
	grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
	echo "--- swap 2 ГБ включён (памяти ${mem_mb} МБ)"
fi

# 3. Docker
export DEBIAN_FRONTEND=noninteractive
retry apt-get update -q
retry apt-get install -y -q git curl openssl ca-certificates dnsutils cron
if ! command -v docker >/dev/null; then
	retry sh -c 'curl -fsSL https://get.docker.com | sh'
fi
usermod -aG docker "$USER_NAME"
systemctl enable --now docker cron
echo "--- $(docker --version)"

# 4. Код FINTRACK
if [ ! -d "$HOME_DIR/d9-guide/.git" ]; then
	retry git clone --branch "$BRANCH" "$REPO" "$HOME_DIR/d9-guide"
fi
chown -R "$USER_NAME:$USER_NAME" "$HOME_DIR/d9-guide"
chmod +x "$HOME_DIR/d9-guide/fintrack/install.sh" "$HOME_DIR/d9-guide/fintrack/deploy/"*.sh 2>/dev/null

if [ -f "$HOME_DIR/d9-guide/fintrack/install.sh" ] && docker --version >/dev/null 2>&1; then
	cat > "$HOME_DIR/FINTRACK_READY" <<'EOF'
Сервер готов. Дальше:
  cd ~/d9-guide/fintrack && ./install.sh
EOF
	chown "$USER_NAME:$USER_NAME" "$HOME_DIR/FINTRACK_READY"
	echo "=== готово $(date -Is) ==="
else
	echo "!!! что-то не установилось, см. лог выше"
fi
