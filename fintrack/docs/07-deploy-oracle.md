# 07. Тестовый сервер на Oracle Cloud (бесплатно)

Тестовый запуск на Oracle Always Free. Потом переезд на платный VPS делается теми же командами (раздел «Переезд»).

Что получится: `https://ваш-домен` → Caddy (HTTPS) → API и бот; PostgreSQL и уведомления работают на том же сервере.

## Быстрый путь (≈25 минут, почти всё делают скрипты)

1. **Oracle**: зарегистрируйтесь на https://signup.cloud.oracle.com (Home Region — например, Frankfurt; поменять потом нельзя).
2. **Сервер**: Compute → Instances → **Create instance**:
   - Image: **Ubuntu 24.04**; Shape: **Ampere VM.Standard.A1.Flex**, 1 OCPU, 6 GB (при *Out of capacity* — другой Availability Domain или **VM.Standard.E2.1.Micro**);
   - **Add SSH keys → Save private key** (сохраните файл ключа);
   - **Show advanced options → Management → Initialization script → Paste cloud-init script** → вставьте целиком файл [`deploy/oracle-init.sh`](../deploy/oracle-init.sh);
   - Create. Запишите **Public IP**.
3. **Порты в облаке**: Networking → Virtual Cloud Networks → ваша сеть → Security Lists → Default → **Add Ingress Rules**: Source CIDR `0.0.0.0/0`, IP Protocol TCP, Destination Port Range `80,443`.
4. **Домен**: на https://www.duckdns.org войдите, создайте поддомен (например, `myfintrack`). Скопируйте **token** вверху страницы — IP скрипт пропишет сам.
5. **Бот**: в https://t.me/BotFather → `/newbot` → скопируйте токен. Свой ID: https://t.me/userinfobot.
6. **Установка** (через 5–7 минут после создания сервера):
   ```bash
   ssh -i путь/к/ключу.key ubuntu@PUBLIC_IP
   cat FINTRACK_READY          # если файла нет — подождите ещё пару минут
   cd ~/d9-guide/fintrack && ./install.sh
   ```
   Скрипт спросит домен, токен бота, Telegram ID и token DuckDNS. Остальное он сделает сам: пароли, HTTPS, бот, ежедневные бэкапы.
7. Откройте бота → `/start` → напишите «такси 1500».

Если что-то пошло не так — запустите `./install.sh` ещё раз (настройки и пароли сохраняются) или смотрите «Диагностику» ниже. Лог подготовки сервера: `cat /var/log/fintrack-init.log`.

---

## Ручная установка (если без скриптов)

## 1. Аккаунт и сервер

1. Зарегистрируйтесь на oracle.com/cloud/free. Карта нужна только для проверки. Платные услуги не включайте (аккаунт остаётся «Always Free»).
2. **Compute → Instances → Create instance**:
   - Image: **Ubuntu 24.04**.
   - Shape: **Ampere → VM.Standard.A1.Flex**, 1 OCPU и 6 GB RAM (этого достаточно, и это в бесплатном лимите).
   - Если пишет *Out of capacity*: попробуйте другой Availability Domain, другое время суток или повторите позже. Запасной вариант: **VM.Standard.E2.1.Micro** (AMD, 1 GB RAM, тоже бесплатно). Тогда обязательно включите swap (шаг 3).
   - Скачайте SSH-ключ (Save private key).
3. Запишите **Public IP** сервера.

## 2. Открыть порты 80 и 443

Нужно в двух местах:
1. **Networking → Virtual Cloud Networks → ваша сеть → Security Lists → Default → Add Ingress Rules**: Source `0.0.0.0/0`, TCP, порты `80` и `443`.
2. На самом сервере (в образах Oracle по умолчанию закрыто iptables):
```bash
ssh -i ключ.key ubuntu@PUBLIC_IP
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

## 3. Подготовить сервер
```bash
sudo apt update && sudo apt -y upgrade
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu && exit     # перелогиньтесь, чтобы группа применилась
# только для сервера с 1 GB RAM:
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 4. Домен (бесплатно)
1. Зайдите на duckdns.org (вход через GitHub или Google), создайте поддомен, например `myfintrack`.
2. В поле *current ip* впишите Public IP сервера → **update ip**.
3. Домен: `myfintrack.duckdns.org`. Проверка: `ping myfintrack.duckdns.org` должен показывать ваш IP.

## 5. Бот
1. В **@BotFather**: `/newbot` → имя (например, *FINTRACK*) → username (например, `my_fintrack_bot`). Токен — только в `.env` на сервере, никуда больше.
2. Свой Telegram ID: напишите **@userinfobot**, он ответит числом.

## 6. Запуск
```bash
git clone https://github.com/pochtamur228-png/d9-guide.git
cd d9-guide && git checkout claude/fintrack-master-plan-ba0iak   # пока работа не влита в main
cd fintrack
cp .env.example .env
chmod 600 .env
nano .env
```
Заполните:
| Переменная | Значение |
|---|---|
| `POSTGRES_PASSWORD` | вывод `openssl rand -hex 24` |
| `FINTRACK_DOMAIN` | `myfintrack.duckdns.org` |
| `FINTRACK_PUBLIC_URL` | `https://myfintrack.duckdns.org` |
| `FINTRACK_BOT_TOKEN` | токен от BotFather |
| `FINTRACK_OWNER_TELEGRAM_ID` | ваш ID |
| `FINTRACK_WEBHOOK_PATH_SECRET` | `openssl rand -hex 32` |
| `FINTRACK_WEBHOOK_HEADER_SECRET` | `openssl rand -hex 32` (другое значение) |

```bash
docker compose up -d --build
docker compose ps                       # все 4 сервиса running
curl https://myfintrack.duckdns.org/healthz   # {"ok":true}
docker compose exec backend python -m app.bot.setup
```
Последняя команда регистрирует вебхук, команды и кнопку Mini App. Все строки должны быть «OK».

Откройте бота → `/start`. Чужие аккаунты получат «Это личный бот».

## 7. Резервные копии
```bash
./deploy/backup.sh                       # проверка вручную
crontab -e                               # добавить строку:
17 3 * * * cd /home/ubuntu/d9-guide/fintrack && ./deploy/backup.sh >> backups/backup.log 2>&1
```
Копии лежат в `fintrack/backups/` и хранятся 14 дней. **На бесплатном сервере данные никто не гарантирует**: время от времени скачивайте копию к себе:
```bash
scp -i ключ.key ubuntu@PUBLIC_IP:d9-guide/fintrack/backups/<файл>.dump .
```
Восстановление: `./deploy/restore.sh backups/<файл>.dump` (спросит подтверждение).

## 8. Обновление
```bash
cd ~/d9-guide && git pull && cd fintrack && docker compose up -d --build
```
Миграции базы применяются автоматически при старте бэкенда.

## 9. Диагностика
| Симптом | Что проверить |
|---|---|
| `curl` по домену не отвечает | порты 80/443 в Security List и iptables (шаг 2), DNS указывает на IP |
| Сертификат не выдан | `docker compose logs caddy`; домен должен указывать на сервер до запуска |
| Бот молчит | `docker compose exec backend python -m app.bot.setup` (покажет последнюю ошибку вебхука), `docker compose logs backend` |
| Нет уведомлений | `docker compose logs worker`; в боте сделайте `/start` |

## Переезд на платный VPS
1. На старом сервере: `./deploy/backup.sh`, скачать файл копии.
2. На новом: шаги 3, 6 (тот же `.env`, поменять домен и IP в DuckDNS или свой домен), `docker compose up -d --build`.
3. `./deploy/restore.sh backups/<файл>.dump`, затем `docker compose exec backend python -m app.bot.setup`.
