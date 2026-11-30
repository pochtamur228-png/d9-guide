"""Форматирование для сообщений бота."""
import html

from app.money import MINOR_PER_UNIT

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
              "ноября", "декабря"]
MONTHS_NOM = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь",
              "Ноябрь", "Декабрь"]
CUR_SIGN = {"KZT": "₸", "USD": "$", "EUR": "€", "RUB": "₽"}


def money(minor: int, currency: str = "KZT", signed: bool = False) -> str:
    sign = "−" if minor < 0 else ("+" if signed and minor > 0 else "")
    q, r = divmod(abs(int(minor)), MINOR_PER_UNIT)
    s = f"{q:,}".replace(",", " ")
    if r:
        s += f",{r:02d}"
    return f"{sign}{s} {CUR_SIGN.get(currency, currency)}"


def esc(s: str) -> str:
    return html.escape(s or "", quote=False)


def plural(n: int, one: str, few: str, many: str) -> str:
    a, b = n % 10, n % 100
    return one if a == 1 and b != 11 else few if 2 <= a <= 4 and not 12 <= b <= 14 else many
