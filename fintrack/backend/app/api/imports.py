from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.common import commit
from app.db import get_session
from app.schemas import KoshelekImportIn
from app.services import legacy_koshelek

router = APIRouter(prefix="/imports")


@router.post("/koshelek")
def koshelek(body: KoshelekImportIn, db: Session = Depends(get_session)):
    """Без confirm — предпросмотр. С confirm=true — перенос одной транзакцией БД (всё или ничего)."""
    if not body.confirm:
        return {"confirmed": False, "preview": legacy_koshelek.preview(db, body.backup)}
    result = legacy_koshelek.run(db, body.backup)
    commit(db)
    return {"confirmed": True, "result": result}
