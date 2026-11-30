"""Зависимость FastAPI: пускаем только владельца с валидной подписью Telegram."""
from fastapi import Header, HTTPException, Request

from app.config import get_settings
from app.security.telegram_auth import InitDataError, TelegramUser, verify_init_data


def require_owner(request: Request, authorization: str | None = Header(default=None)) -> TelegramUser:
    s = get_settings()
    if not authorization or not authorization.startswith("tma "):
        raise HTTPException(401, detail="unauthorized")
    try:
        user = verify_init_data(authorization[4:], s.bot_token, s.initdata_max_age)
    except InitDataError:
        raise HTTPException(401, detail="unauthorized") from None
    if user.id != s.owner_telegram_id:
        raise HTTPException(403, detail="forbidden")
    request.state.user = user
    return user
