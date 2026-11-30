from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.ledger import LedgerError


def commit(db: Session) -> None:
    """COMMIT с переводом нарушений целостности (включая отложенные триггеры) в понятную ошибку."""
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise LedgerError("integrity_error", "Операция нарушает правила учёта и не сохранена", 409) from e
