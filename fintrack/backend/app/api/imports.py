"""Импорт: перенос из Кошелька и банковские выписки CSV/XLSX (предпросмотр → подтверждение)."""
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.common import commit
from app.config import get_settings
from app.db import get_session
from app.models import Category, ImportBatch, ImportRow, Wallet
from app.money import from_minor
from app.schemas import KoshelekImportIn, Strict
from app.services import legacy_koshelek, statement
from app.services.statement import StatementError
from app.timeutil import tz

router = APIRouter(prefix="/imports")


@router.post("/koshelek")
def koshelek(body: KoshelekImportIn, db: Session = Depends(get_session)):
    """Без confirm — предпросмотр. С confirm=true — перенос одной транзакцией БД (всё или ничего)."""
    if not body.confirm:
        return {"confirmed": False, "preview": legacy_koshelek.preview(db, body.backup)}
    result = legacy_koshelek.run(db, body.backup)
    commit(db)
    return {"confirmed": True, "result": result}


# ---------------------------------------------------------------- выписки

def _batch_out(db: Session, b: ImportBatch) -> dict[str, Any]:
    w = db.get(Wallet, b.wallet_id) if b.wallet_id else None
    counts = dict(db.execute(select(ImportRow.decision, func.count()).where(ImportRow.batch_id == b.id)
                             .group_by(ImportRow.decision)).all())
    return {"id": b.id, "filename": b.filename, "format": b.source_format, "status": b.status,
            "wallet_id": b.wallet_id, "wallet": w.name if w else None, "currency": w.currency if w else None,
            "total_rows": b.total_rows, "to_import": counts.get("import", 0), "to_skip": counts.get("skip", 0),
            "duplicate_rows": b.duplicate_rows, "error_rows": b.error_rows, "imported_rows": b.imported_rows,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "committed_at": b.committed_at.isoformat() if b.committed_at else None,
            "headers": b.mapping.get("headers", []), "mapping": b.mapping.get("map"),
            "date_formats": statement.DATE_FORMATS}


def _row_out(r: ImportRow, cats: dict[int, Category]) -> dict[str, Any]:
    c = cats.get(r.category_id) if r.category_id else None
    return {"id": r.id, "row_no": r.row_no, "cells": r.raw.get("cells", []),
            "occurred_at": r.occurred_at.astimezone(tz()).isoformat() if r.occurred_at else None,
            "amount": from_minor(r.amount_minor) if r.amount_minor is not None else None,
            "description": r.description, "kind": r.kind, "to_wallet_id": r.to_wallet_id,
            "category_id": r.category_id, "category": f"{c.icon} {c.name}".strip() if c else None,
            "category_auto": r.category_auto, "decision": r.decision, "error": r.error,
            "duplicate_reason": r.duplicate_reason, "transaction_id": r.transaction_id}


def _get(db: Session, batch_id: int) -> ImportBatch:
    b = db.get(ImportBatch, batch_id)
    if b is None or b.source_format not in ("csv", "xlsx"):
        raise StatementError("not_found", "Импорт не найден", 404)
    return b


def _full(db: Session, b: ImportBatch, offset: int = 0, limit: int = 500) -> dict[str, Any]:
    cats = {c.id: c for c in db.scalars(select(Category))}
    rows = db.scalars(select(ImportRow).where(ImportRow.batch_id == b.id).order_by(ImportRow.row_no)
                      .offset(offset).limit(limit))
    out = _batch_out(db, b)
    out["rows"] = [_row_out(r, cats) for r in rows]
    prev = db.scalar(select(ImportBatch.id).where(ImportBatch.file_sha256 == b.file_sha256, ImportBatch.id != b.id,
                                                  ImportBatch.status == "committed").limit(1))
    out["same_file_imported_before"] = prev is not None
    return out


@router.get("")
def history(db: Session = Depends(get_session)):
    rows = db.scalars(select(ImportBatch).where(ImportBatch.source_format.in_(("csv", "xlsx")))
                      .order_by(ImportBatch.id.desc()).limit(50))
    return [{k: v for k, v in _batch_out(db, b).items() if k not in ("headers", "mapping", "date_formats")}
            for b in rows]


@router.post("", status_code=201)
async def upload(file: UploadFile = File(...), wallet_id: int = Form(...), db: Session = Depends(get_session)):
    limit = get_settings().max_upload_bytes
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise StatementError("too_big", f"Файл больше {limit // 1024 // 1024} МБ")
    if not content:
        raise StatementError("empty", "Пустой файл")
    b = statement.create_batch(db, content, file.filename or "statement", wallet_id)
    commit(db)
    return _full(db, b)


@router.get("/{batch_id}")
def get_batch(batch_id: int, offset: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=1000),
              db: Session = Depends(get_session)):
    return _full(db, _get(db, batch_id), offset, limit)


class MappingIn(Strict):
    date_col: int | None = None
    date_format: str | None = None
    mode: str = Field(default="signed", pattern="^(signed|split)$")
    amount_col: int | None = None
    income_col: int | None = None
    expense_col: int | None = None
    description_cols: list[int] = Field(default_factory=list, max_length=5)
    invert: bool = False


@router.put("/{batch_id}/mapping")
def set_mapping(batch_id: int, body: MappingIn, db: Session = Depends(get_session)):
    b = _get(db, batch_id)
    statement.apply_mapping(db, b, body.model_dump())
    commit(db)
    return _full(db, b)


class RowChange(Strict):
    id: int
    decision: str | None = None
    kind: str | None = None
    to_wallet_id: int | None = None
    category_id: int | None = None


class RowsIn(Strict):
    rows: list[RowChange] = Field(max_length=1000)


@router.patch("/{batch_id}/rows")
def change_rows(batch_id: int, body: RowsIn, db: Session = Depends(get_session)):
    b = _get(db, batch_id)
    statement.update_rows(db, b, [r.model_dump(exclude_unset=True) for r in body.rows])
    commit(db)
    return _full(db, b)


@router.post("/{batch_id}/commit")
def commit_import(batch_id: int, db: Session = Depends(get_session)):
    _get(db, batch_id)
    b = statement.commit_batch(db, batch_id)
    commit(db)
    return {k: v for k, v in _batch_out(db, b).items() if k not in ("headers", "mapping", "date_formats")}


@router.post("/{batch_id}/cancel")
def cancel_import(batch_id: int, db: Session = Depends(get_session)):
    _get(db, batch_id)
    b = statement.cancel_batch(db, batch_id)
    commit(db)
    return {"id": b.id, "status": b.status}
