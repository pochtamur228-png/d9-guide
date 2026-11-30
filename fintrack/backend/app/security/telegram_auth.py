"""Проверка Telegram Mini App initData.

https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token)
hash       = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))
"""
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl


class InitDataError(Exception):
    """Подпись отсутствует, неверна или устарела."""


@dataclass(frozen=True)
class TelegramUser:
    id: int
    first_name: str
    username: str | None
    language_code: str | None


def _secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def sign_init_data(fields: dict[str, str], bot_token: str) -> str:
    """Подписать initData (используется в тестах). Возвращает строку query."""
    from urllib.parse import urlencode

    dcs = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    h = hmac.new(_secret_key(bot_token), dcs.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": h})


def verify_init_data(init_data: str, bot_token: str, max_age: int, now: float | None = None) -> TelegramUser:
    if not init_data or len(init_data) > 4096:
        raise InitDataError("empty")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as e:
        raise InitDataError("malformed") from e
    data = dict(pairs)
    if len(data) != len(pairs):
        raise InitDataError("duplicate keys")
    received = data.pop("hash", None)
    if not received:
        raise InitDataError("no hash")
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    expected = hmac.new(_secret_key(bot_token), dcs.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise InitDataError("bad signature")

    try:
        auth_date = int(data["auth_date"])
    except (KeyError, ValueError) as e:
        raise InitDataError("no auth_date") from e
    now = time.time() if now is None else now
    if auth_date > now + 60 or now - auth_date > max_age:
        raise InitDataError("expired")

    try:
        u = json.loads(data["user"])
        return TelegramUser(
            id=int(u["id"]),
            first_name=str(u.get("first_name", "")),
            username=u.get("username"),
            language_code=u.get("language_code"),
        )
    except (KeyError, ValueError, TypeError) as e:
        raise InitDataError("no user") from e
