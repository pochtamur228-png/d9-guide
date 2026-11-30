import re
import secrets

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.common import commit
from app.db import get_session
from app.models import Category
from app.schemas import CategoryCreate, CategoryOut, CategoryPatch
from app.services.ledger import LedgerError

router = APIRouter(prefix="/categories")


@router.get("", response_model=list[CategoryOut])
def list_categories(include_archived: bool = False, db: Session = Depends(get_session)):
    q = select(Category).order_by(Category.kind, Category.sort_order, Category.id)
    if not include_archived:
        q = q.where(Category.is_archived.is_(False))
    return [CategoryOut.of(c) for c in db.scalars(q)]


@router.post("", response_model=CategoryOut, status_code=201)
def create(body: CategoryCreate, db: Session = Depends(get_session)):
    name = " ".join(body.name.split())
    dup = db.scalar(select(Category.id).where(Category.kind == body.kind, func.lower(Category.name) == name.lower(),
                                              Category.is_archived.is_(False)))
    if dup:
        raise LedgerError("name_taken", "Такая категория уже есть", 409)
    code = "user_" + (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:20] or "c") + "_" + secrets.token_hex(3)
    c = Category(code=code, name=name, kind=body.kind, icon=body.icon, is_system=False, sort_order=1000)
    db.add(c)
    commit(db)
    return CategoryOut.of(c)


@router.patch("/{category_id}", response_model=CategoryOut)
def patch(category_id: int, body: CategoryPatch, db: Session = Depends(get_session)):
    c = db.get(Category, category_id)
    if c is None:
        raise LedgerError("category_not_found", "Категория не найдена", 404)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(c, k, " ".join(v.split()) if k == "name" else v)
    commit(db)
    return CategoryOut.of(c)
