from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.common import commit
from app.db import get_session
from app.models import OwnerSettings
from app.money import from_minor
from app.schemas import SettingsOut, SettingsPatch
from app.security.telegram_auth import TelegramUser
from app.security.deps import require_owner
from app.services import ledger

router = APIRouter()


def _out(s: OwnerSettings) -> SettingsOut:
    return SettingsOut(
        theme=s.theme, base_currency=s.base_currency, timezone=s.timezone, notify_daily=s.notify_daily,
        notify_weekly=s.notify_weekly, notify_monthly=s.notify_monthly, notify_budget=s.notify_budget,
        notify_goals=s.notify_goals, notify_large_expense=s.notify_large_expense,
        large_expense_threshold=from_minor(s.large_expense_threshold_minor), daily_summary_time=s.daily_summary_time,
    )


@router.get("/me")
def me(user: TelegramUser = Depends(require_owner), db: Session = Depends(get_session)):
    s = db.get(OwnerSettings, 1)
    return {"telegram_id": user.id, "first_name": user.first_name, "settings": _out(s)}


@router.patch("/settings", response_model=SettingsOut)
def patch_settings(body: SettingsPatch, db: Session = Depends(get_session)):
    s = db.get(OwnerSettings, 1)
    data = body.model_dump(exclude_unset=True)
    if "large_expense_threshold" in data:
        if data["large_expense_threshold"] is not None:
            s.large_expense_threshold_minor = data["large_expense_threshold"]
        data.pop("large_expense_threshold")
    for k, v in data.items():
        if v is not None:
            setattr(s, k, v)
    commit(db)
    return _out(s)


@router.get("/system/integrity")
def integrity(db: Session = Depends(get_session)):
    return ledger.integrity_report(db)
