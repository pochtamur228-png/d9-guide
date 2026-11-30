"""Деньги: только целые тиыны (minor units). Никаких float."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MINOR_PER_UNIT = 100
MAX_ABS_MINOR = 10**15  # 10 трлн ₸ — защита от опечаток и переполнения


class MoneyError(ValueError):
    pass


def to_minor(value: "str | int | Decimal") -> int:
    """'4 500,50' / '4500.5' / 4500 / Decimal → 450050. float запрещён."""
    if isinstance(value, bool) or isinstance(value, float):
        raise MoneyError("Сумма должна быть строкой, целым числом или Decimal")
    if isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, Decimal):
        d = value
    elif isinstance(value, str):
        s = value.strip().replace(" ", "").replace(" ", "").replace(" ", "")
        s = s.replace("₸", "").replace(",", ".")
        if not s:
            raise MoneyError("Пустая сумма")
        try:
            d = Decimal(s)
        except InvalidOperation as e:
            raise MoneyError("Неверный формат суммы") from e
    else:
        raise MoneyError("Неверный тип суммы")
    if not d.is_finite():
        raise MoneyError("Неверная сумма")
    if d != d.quantize(Decimal("0.01")):
        raise MoneyError("Не больше двух знаков после запятой")
    minor = int((d * MINOR_PER_UNIT).to_integral_value(rounding=ROUND_HALF_UP))
    if abs(minor) > MAX_ABS_MINOR:
        raise MoneyError("Слишком большая сумма")
    return minor


def from_minor(minor: int) -> str:
    """450050 → '4500.50'."""
    sign = "-" if minor < 0 else ""
    q, r = divmod(abs(int(minor)), MINOR_PER_UNIT)
    return f"{sign}{q}.{r:02d}"
