"""Вебхук Telegram и внешний запуск уведомлений. Не входят в /api/v1: своя защита секретами."""
import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.bot import handlers
from app.bot.telegram import get_telegram
from app.config import get_settings
from app.db import get_session
from app.services import notifications

router = APIRouter(include_in_schema=False)
log = logging.getLogger("fintrack.webhook")


def _eq(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


@router.post("/telegram/webhook/{path_secret}")
async def webhook(path_secret: str, request: Request, db: Session = Depends(get_session),
                  x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    s = get_settings()
    if not _eq(path_secret, s.webhook_path_secret) or not _eq(x_telegram_bot_api_secret_token or "",
                                                               s.webhook_header_secret):
        raise HTTPException(404, detail="not_found")
    try:
        update = await request.json()
    except ValueError:
        return {"ok": True}
    if not isinstance(update, dict):
        return {"ok": True}
    try:
        handlers.handle_update(db, get_telegram(), update)
    except Exception as e:  # не даём Telegram бесконечно повторять «ядовитое» обновление
        db.rollback()
        log.error("update failed: %s", type(e).__name__)
    return {"ok": True}


@router.post("/internal/cron/{secret}")
def cron(secret: str, db: Session = Depends(get_session)):
    if not _eq(secret, get_settings().cron_secret):
        raise HTTPException(404, detail="not_found")
    return {"sent": notifications.run_scheduled(db, get_telegram())}
