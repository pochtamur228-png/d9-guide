"""Минимальный клиент Telegram Bot API. В логи не пишем тексты сообщений: там суммы."""
import logging
from typing import Any, Protocol

import httpx

from app.config import get_settings

log = logging.getLogger("fintrack.telegram")


class TelegramAPI(Protocol):
    def call(self, method: str, **params: Any) -> dict[str, Any] | None: ...


class HttpTelegram:
    def __init__(self, token: str, timeout: float = 10.0):
        self._base = f"https://api.telegram.org/bot{token}/"
        self._client = httpx.Client(timeout=timeout)

    def call(self, method: str, **params: Any) -> dict[str, Any] | None:
        try:
            r = self._client.post(self._base + method, json={k: v for k, v in params.items() if v is not None})
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("telegram %s failed: %s", method, type(e).__name__)
            return None
        if not data.get("ok"):
            log.warning("telegram %s error %s: %s", method, data.get("error_code"), data.get("description"))
            return None
        return data.get("result")


_client: TelegramAPI | None = None


def get_telegram() -> TelegramAPI:
    global _client
    if _client is None:
        _client = HttpTelegram(get_settings().bot_token)
    return _client


def set_telegram(client: TelegramAPI | None) -> None:
    """Подмена клиента (тесты)."""
    global _client
    _client = client
