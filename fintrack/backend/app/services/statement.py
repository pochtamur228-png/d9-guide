"""Импорт банковских выписок CSV/XLSX: чтение → сопоставление колонок → предпросмотр → подтверждение.

Файл на диск не сохраняется: строки хранятся в import_rows (для предпросмотра и истории), от файла — только SHA-256.
Ничего не записывается в операции до явного подтверждения (commit).
"""
import csv
import hashlib
import io
import re
from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Category, ImportBatch, ImportRow, Wallet
from app.services.ledger import LedgerError
from app.timeutil import now_local, tz
from integrations.banking import import_service
from integrations.banking.models import NormalizedTransaction

MAX_ROWS = 10_000
EXCEL_PREFIX = "excel-dt:"

DATE_FORMATS = ["%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%d.%m.%y %H:%M", "%d.%m.%y",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y"]

H_DATE = re.compile(r"дата|date|день|время операции")
H_AMOUNT = re.compile(r"сумма|amount|^sum$|сумма операции")
H_INCOME = re.compile(r"приход|поступлен|зачислен|кредит|credit|income|пополнен")
H_EXPENSE = re.compile(r"расход|списан|дебет|debit|expense|снят")
H_DESC = re.compile(r"описан|назначен|детал|description|details|^операция|контрагент|получател|merchant|комментар|примечан|место")
H_SKIP = re.compile(r"комисс|fee|остаток|balance|курс|rate")


class StatementError(LedgerError):
    pass


# ---------------------------------------------------------------- чтение файла

def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return EXCEL_PREFIX + v.isoformat()
    if isinstance(v, float):
        return format(Decimal(repr(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
    return str(v).strip()


def _read_csv(content: bytes) -> tuple[list[list[str]], dict[str, str]]:
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise StatementError("bad_encoding", "Не удалось прочитать файл: неизвестная кодировка")
    sample = text[:20000]
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except csv.Error:
        delim = max(";,\t|", key=sample.count)
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)]
    return rows, {"encoding": enc, "delimiter": delim}


def _read_xlsx(content: bytes) -> tuple[list[list[str]], dict[str, str]]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:  # повреждённый или не тот формат
        raise StatementError("bad_file", "Не удалось открыть Excel-файл. Нужен формат .xlsx") from e
    ws = wb.worksheets[0]
    rows = []
    for r in ws.iter_rows(values_only=True):
        rows.append([_cell(v) for v in r])
        if len(rows) > MAX_ROWS + 50:
            break
    wb.close()
    return rows, {"sheet": ws.title}


def _is_numberish(s: str) -> bool:
    return bool(re.fullmatch(r"[-+−(]?[\d\s.,]+\)?", s)) or s.startswith(EXCEL_PREFIX)


def read_table(content: bytes, filename: str) -> tuple[list[str], list[list[str]], str, dict[str, str]]:
    name = filename.lower()
    if name.endswith(".xlsx"):
        rows, meta = _read_xlsx(content)
        fmt = "xlsx"
    elif name.endswith((".csv", ".txt")):
        rows, meta = _read_csv(content)
        fmt = "csv"
    elif name.endswith(".xls"):
        raise StatementError("xls_unsupported", "Старый формат .xls не поддерживается. Сохраните файл как .xlsx или .csv")
    elif name.endswith(".pdf"):
        raise StatementError("pdf_unsupported", "PDF-выписки пока не поддерживаются. Нужен CSV или Excel (.xlsx)")
    else:
        raise StatementError("bad_format", "Поддерживаются файлы .csv и .xlsx")
    rows = [r for r in rows if any(c for c in r)]
    header_idx = None
    for i, r in enumerate(rows[:15]):
        filled = [c for c in r if c]
        if len(filled) >= 2 and sum(not _is_numberish(c) for c in filled) >= max(2, len(filled) // 2) \
                and i + 1 < len(rows):
            header_idx = i
            break
    if header_idx is None:
        raise StatementError("no_header", "Не нашёл строку с названиями колонок (Дата, Сумма, Описание…)")
    width = max(len(r) for r in rows[header_idx:])
    headers = [(rows[header_idx][i] if i < len(rows[header_idx]) else "") or f"Колонка {i + 1}" for i in range(width)]
    data = [r + [""] * (width - len(r)) for r in rows[header_idx + 1:]]
    if not data:
        raise StatementError("empty", "В файле нет строк с операциями")
    if len(data) > MAX_ROWS:
        raise StatementError("too_many_rows", f"Слишком много строк (больше {MAX_ROWS}). Разбейте выписку на части")
    return headers, data, fmt, meta


# ---------------------------------------------------------------- значения

def parse_amount(s: str) -> int:
    """'- 1 234,56 ₸' / '(1,234.56)' / '1234.5' / '+5 000' / '1.500' → тиыны со знаком.

    Правила разделителей: если есть и точка, и запятая — десятичный тот, что правее.
    Если разделитель один раз и после него 1–2 цифры — десятичный, иначе — разделитель тысяч."""
    v = (s or "").strip()
    if not v:
        raise ValueError("empty")
    neg = False
    if v.startswith("(") and v.endswith(")"):
        neg, v = True, v[1:-1]
    v = v.replace("−", "-").replace("–", "-")
    v = re.sub(r"[^\d,.\-+]", "", v)
    if v.startswith("-"):
        neg, v = True, v[1:]
    v = v.lstrip("+")
    if not re.fullmatch(r"[\d.,]*\d[\d.,]*", v):
        raise ValueError("bad number")
    if "." in v and "," in v:
        dec = "." if v.rfind(".") > v.rfind(",") else ","
        other = "," if dec == "." else "."
        v = v.replace(other, "").replace(dec, ".")
    elif "." in v or "," in v:
        sep = "." if "." in v else ","
        tail = v.rsplit(sep, 1)[1]
        if v.count(sep) == 1 and len(tail) in (1, 2):
            v = v.replace(sep, ".")
        else:
            v = v.replace(sep, "")
    if v.count(".") > 1:
        raise ValueError("bad number")
    try:
        d = Decimal(v)
    except InvalidOperation as e:
        raise ValueError("bad number") from e
    minor = int((d * 100).to_integral_value(rounding=ROUND_HALF_UP))
    if minor == 0:
        raise ValueError("zero")
    if abs(minor) > 10 ** 15:
        raise ValueError("too big")
    return -minor if neg else minor


def detect_date_format(values: list[str]) -> str | None:
    vals = [v for v in values if v and not v.startswith(EXCEL_PREFIX)][:200]
    if not vals:
        return None
    for fmt in DATE_FORMATS:
        ok = 0
        for v in vals:
            try:
                datetime.strptime(v, fmt)
                ok += 1
            except ValueError:
                pass
        if ok >= max(1, int(len(vals) * 0.8)):
            return fmt
    return None


def parse_date(v: str, fmt: str | None) -> datetime:
    if v.startswith(EXCEL_PREFIX):
        d = datetime.fromisoformat(v[len(EXCEL_PREFIX):])
        has_time = len(v) > len(EXCEL_PREFIX) + 10 and d.time() != time(0, 0)
    else:
        if not fmt:
            raise ValueError("format")
        d = datetime.strptime(v.strip(), fmt)
        has_time = "%H" in fmt
    if not has_time:
        d = d.replace(hour=12)  # только дата — полдень, чтобы не съехать на соседний день
    return d.replace(tzinfo=tz()) if d.tzinfo is None else d


# ---------------------------------------------------------------- сопоставление колонок

def guess_mapping(headers: list[str], data: list[list[str]]) -> dict[str, Any]:
    low = [h.lower().strip() for h in headers]

    def find(rx: re.Pattern, exclude: set[int] = frozenset()) -> int | None:
        for i, h in enumerate(low):
            if i not in exclude and rx.search(h) and not H_SKIP.search(h):
                return i
        return None

    date_col = find(H_DATE)
    amount_col = find(H_AMOUNT, {date_col} if date_col is not None else set())
    income_col = find(H_INCOME)
    expense_col = find(H_EXPENSE)
    used = {x for x in (date_col, amount_col, income_col, expense_col) if x is not None}
    desc_cols = [i for i, h in enumerate(low) if i not in used and H_DESC.search(h)]
    mode = "signed" if amount_col is not None or not (income_col is not None and expense_col is not None) else "split"
    fmt = detect_date_format([r[date_col] for r in data]) if date_col is not None else None
    return {"date_col": date_col, "date_format": fmt, "mode": mode,
            "amount_col": amount_col if mode == "signed" else None,
            "income_col": income_col if mode == "split" else None,
            "expense_col": expense_col if mode == "split" else None,
            "description_cols": desc_cols, "invert": False}


def validate_mapping(m: dict[str, Any], width: int) -> dict[str, Any]:
    def col(name: str) -> int | None:
        v = m.get(name)
        if v is None:
            return None
        if not isinstance(v, int) or not 0 <= v < width:
            raise StatementError("bad_mapping", f"Неверная колонка: {name}")
        return v

    out = {"date_col": col("date_col"), "mode": m.get("mode", "signed"), "amount_col": col("amount_col"),
           "income_col": col("income_col"), "expense_col": col("expense_col"),
           "description_cols": [c for c in (m.get("description_cols") or []) if isinstance(c, int) and 0 <= c < width][:5],
           "invert": bool(m.get("invert")), "date_format": m.get("date_format")}
    if out["mode"] not in ("signed", "split"):
        raise StatementError("bad_mapping", "Неверный режим сумм")
    if out["date_col"] is None:
        raise StatementError("bad_mapping", "Укажите колонку с датой")
    if out["mode"] == "signed" and out["amount_col"] is None:
        raise StatementError("bad_mapping", "Укажите колонку с суммой")
    if out["mode"] == "split" and (out["income_col"] is None or out["expense_col"] is None):
        raise StatementError("bad_mapping", "Укажите колонки поступлений и списаний")
    if out["date_format"] is not None and out["date_format"] not in DATE_FORMATS:
        raise StatementError("bad_mapping", "Неизвестный формат даты")
    return out


# ---------------------------------------------------------------- партия импорта

def create_batch(db: Session, content: bytes, filename: str, wallet_id: int) -> ImportBatch:
    wallet = db.get(Wallet, wallet_id)
    if wallet is None or not wallet.is_active:
        raise StatementError("wallet", "Выберите активный кошелёк, к которому относится выписка")
    headers, data, fmt, meta = read_table(content, filename)
    sha = hashlib.sha256(content).hexdigest()
    batch = ImportBatch(filename=filename[:255], file_sha256=sha, wallet_id=wallet.id, source_format=fmt,
                        status="preview", total_rows=len(data),
                        mapping={"headers": headers, "meta": meta, "map": guess_mapping(headers, data)})
    db.add(batch)
    db.flush()
    db.add_all(ImportRow(batch_id=batch.id, row_no=i + 1, raw={"cells": r}) for i, r in enumerate(data))
    db.flush()
    apply_mapping(db, batch, batch.mapping["map"], strict=False)
    return batch


def apply_mapping(db: Session, batch: ImportBatch, mapping: dict[str, Any], strict: bool = True) -> None:
    if batch.status != "preview":
        raise StatementError("not_preview", "Этот импорт уже завершён или отменён", 409)
    headers = batch.mapping["headers"]
    rows = list(db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id).order_by(ImportRow.row_no)))
    try:
        m = validate_mapping(mapping, len(headers))
    except StatementError:
        if strict:
            raise
        m = None
    if m and m["date_format"] is None:
        m["date_format"] = detect_date_format([r.raw["cells"][m["date_col"]] for r in rows])
    batch.mapping = {**batch.mapping, "map": m or mapping}

    wallet = db.get(Wallet, batch.wallet_id)
    parsed: list[tuple[ImportRow, NormalizedTransaction]] = []
    for r in rows:
        r.transaction_id = None
        r.to_wallet_id = None
        r.duplicate_of_id = None
        r.duplicate_reason = None
        r.external_key = None
        if m is None:
            r.error, r.decision, r.kind, r.amount_minor, r.occurred_at = "Колонки не сопоставлены", "skip", None, None, None
            continue
        cells = r.raw["cells"]
        try:
            when = parse_date(cells[m["date_col"]], m["date_format"])
        except (ValueError, IndexError):
            r.error, r.decision, r.kind, r.amount_minor, r.occurred_at = "Не распознана дата", "skip", None, None, None
            continue
        try:
            if m["mode"] == "signed":
                amount = parse_amount(cells[m["amount_col"]])
            else:
                inc, exp = cells[m["income_col"]].strip(), cells[m["expense_col"]].strip()
                amount = abs(parse_amount(inc)) if inc and inc not in ("0", "0,00", "0.00") else -abs(parse_amount(exp))
            if m["invert"]:
                amount = -amount
        except (ValueError, IndexError):
            r.error, r.decision, r.kind, r.amount_minor, r.occurred_at = "Не распознана сумма", "skip", None, None, when
            continue
        desc = " · ".join(cells[c] for c in m["description_cols"] if cells[c].strip())[:500]
        r.occurred_at, r.amount_minor, r.description, r.error = when, amount, desc, None
        r.kind = "income" if amount > 0 else "expense"
        cid = import_service.guess_category(db, r.kind, desc)
        r.category_id, r.category_auto = cid, True
        parsed.append((r, NormalizedTransaction(occurred_at=when, amount_minor=amount, currency=wallet.currency,
                                                description=desc)))
    if parsed:
        keys = import_service.assign_keys(wallet.id, [p[1] for p in parsed])
        reasons = import_service.duplicate_reasons(db, wallet.id, [p[1] for p in parsed], keys)
        for (r, _), key, reason in zip(parsed, keys, reasons, strict=True):
            r.external_key = key
            r.duplicate_reason = reason
            r.decision = "skip" if reason else "import"
    batch.error_rows = sum(1 for r in rows if r.error)
    batch.duplicate_rows = sum(1 for r in rows if r.duplicate_reason)
    db.flush()


def update_rows(db: Session, batch: ImportBatch, changes: list[dict[str, Any]]) -> None:
    if batch.status != "preview":
        raise StatementError("not_preview", "Этот импорт уже завершён или отменён", 409)
    by_id = {r.id: r for r in db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id))}
    cats = {c.id: c for c in db.scalars(select(Category))}
    for ch in changes:
        r = by_id.get(ch.get("id"))
        if r is None:
            raise StatementError("row_not_found", "Строка не найдена", 404)
        if "decision" in ch:
            if ch["decision"] not in ("import", "skip"):
                raise StatementError("bad_decision", "Неверное решение")
            if ch["decision"] == "import" and r.error:
                raise StatementError("row_error", f"Строку {r.row_no} нельзя импортировать: {r.error}")
            r.decision = ch["decision"]
        if "kind" in ch:
            if r.error:
                continue
            if ch["kind"] == "transfer":
                tw = ch.get("to_wallet_id")
                w = db.get(Wallet, tw) if tw else None
                if w is None or not w.is_active or w.id == batch.wallet_id:
                    raise StatementError("bad_wallet", "Выберите другой свой кошелёк для перевода")
                r.kind, r.to_wallet_id, r.category_id = "transfer", w.id, None
            elif ch["kind"] in ("income", "expense"):
                r.kind = "income" if (r.amount_minor or 0) > 0 else "expense"
                r.to_wallet_id = None
            else:
                raise StatementError("bad_kind", "Неверный вид")
        if "category_id" in ch and r.kind in ("income", "expense"):
            c = cats.get(ch["category_id"])
            if c is None or c.kind != r.kind or c.is_archived:
                raise StatementError("bad_category", f"Категория не подходит к строке {r.row_no}")
            r.category_id, r.category_auto = c.id, False
    db.flush()


def commit_batch(db: Session, batch_id: int) -> ImportBatch:
    batch = db.scalars(select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update()).first()
    if batch is None:
        raise StatementError("not_found", "Импорт не найден", 404)
    if batch.status == "committed":
        return batch  # повторное подтверждение ничего не дублирует
    if batch.status != "preview":
        raise StatementError("not_preview", "Импорт отменён", 409)
    wallet = db.get(Wallet, batch.wallet_id)
    if not wallet.is_active:
        raise StatementError("wallet_archived", f"Кошелёк «{wallet.name}» в архиве")
    imported = dup = 0
    for r in db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id, ImportRow.decision == "import",
                                                ImportRow.error.is_(None)).order_by(ImportRow.row_no)):
        item = NormalizedTransaction(occurred_at=r.occurred_at, amount_minor=r.amount_minor,
                                     currency=wallet.currency, description=r.description)
        cat = r.category_id
        if r.kind in ("income", "expense") and cat is None:
            cat = import_service.fallback_category(db, r.kind)
        tx, created = import_service.create_for(db, wallet, item, kind=r.kind, category_id=cat,
                                                to_wallet_id=r.to_wallet_id, source="import", batch_id=batch.id,
                                                key=r.external_key)
        r.transaction_id = tx.id
        imported += created
        dup += not created
    batch.status = "committed"
    batch.imported_rows = imported
    batch.duplicate_rows = batch.duplicate_rows + dup
    batch.committed_at = now_local()
    db.flush()
    return batch


def cancel_batch(db: Session, batch_id: int) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise StatementError("not_found", "Импорт не найден", 404)
    if batch.status == "committed":
        raise StatementError("committed", "Импорт уже выполнен. Отдельные операции можно отменить в списке операций", 409)
    batch.status = "cancelled"
    db.execute(delete(ImportRow).where(ImportRow.batch_id == batch.id))  # содержимое выписки больше не храним
    db.flush()
    return batch
