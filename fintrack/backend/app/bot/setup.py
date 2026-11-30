"""Настройка бота: `python -m app.bot.setup`.

Регистрирует вебхук с секретом, команды и кнопку меню Mini App. Нужны переменные
FINTRACK_BOT_TOKEN, FINTRACK_PUBLIC_URL, FINTRACK_WEBHOOK_PATH_SECRET, FINTRACK_WEBHOOK_HEADER_SECRET.
"""
import sys

from app.bot.telegram import get_telegram
from app.config import get_settings

COMMANDS = [
    ("balance", "Остатки по кошелькам"),
    ("add", "Добавить операцию"),
    ("report", "Отчёт за месяц (или: неделя, год)"),
    ("goals", "Цели и сколько откладывать"),
    ("help", "Как пользоваться"),
]


def main() -> int:
    s = get_settings()
    missing = [n for n, v in (("FINTRACK_PUBLIC_URL", s.public_url),
                              ("FINTRACK_WEBHOOK_PATH_SECRET", s.webhook_path_secret),
                              ("FINTRACK_WEBHOOK_HEADER_SECRET", s.webhook_header_secret)) if not v]
    if missing:
        print("Не заданы:", ", ".join(missing))
        return 1
    if not s.public_url.startswith("https://"):
        print("FINTRACK_PUBLIC_URL должен начинаться с https://")
        return 1
    if len(s.webhook_path_secret) < 32 or len(s.webhook_header_secret) < 32:
        print("Секреты вебхука должны быть не короче 32 символов (openssl rand -hex 32)")
        return 1
    tg = get_telegram()
    ok = tg.call("setWebhook", url=f"{s.public_url.rstrip('/')}/telegram/webhook/{s.webhook_path_secret}",
                 secret_token=s.webhook_header_secret, allowed_updates=["message", "callback_query"],
                 max_connections=5)
    print("Вебхук:", "OK" if ok else "ОШИБКА")
    print("Команды:", "OK" if tg.call("setMyCommands", commands=[{"command": c, "description": d}
                                                                for c, d in COMMANDS]) else "ОШИБКА")
    if s.mini_app_url:
        r = tg.call("setChatMenuButton", menu_button={"type": "web_app", "text": "FINTRACK",
                                                     "web_app": {"url": s.mini_app_url}})
        print("Кнопка Mini App:", "OK" if r else "ОШИБКА")
    info = tg.call("getWebhookInfo") or {}
    if info.get("last_error_message"):
        print("Последняя ошибка вебхука:", info["last_error_message"])
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
