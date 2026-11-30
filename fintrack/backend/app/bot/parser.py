"""Разбор фраз вроде «Купил продукты на 4500 тенге с Kaspi», «Перевёл 20000 с Kaspi на наличные».

Логика сумм, чисел словами, дат и нескольких записей в одной фразе перенесена из money/parse.js.
Добавлено: распознавание кошельков и переводов между своими кошельками.

Парсер ничего не придумывает: если не нашёл категорию или кошелёк, поле остаётся пустым,
и бот задаёт один уточняющий вопрос.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

# ------------------------------------------------------------------ справочники

@dataclass(frozen=True)
class WalletRef:
    id: int
    name: str
    type: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class CategoryRef:
    id: int
    code: str
    name: str
    kind: str


@dataclass
class Draft:
    amount: Decimal | None
    kind: str | None  # income | expense | transfer
    category_code: str | None = None
    category_id: int | None = None
    wallet_id: int | None = None
    to_wallet_id: int | None = None
    on_date: date | None = None  # None — сегодня
    description: str = ""
    notes: list[str] = field(default_factory=list)

    def missing(self) -> str | None:
        """Первое недостающее поле (для одного уточняющего вопроса)."""
        if self.amount is None or self.amount <= 0:
            return "amount"
        if self.kind in ("income", "expense") and self.category_id is None:
            return "category"
        if self.wallet_id is None:
            return "wallet"
        if self.kind == "transfer" and self.to_wallet_id is None:
            return "to_wallet"
        return None


# Ключевые слова — начала слов. Порядок важен: первая подходящая категория побеждает.
EXPENSE_RULES: list[tuple[str, str]] = [
    ("subscriptions", "подписк|netflix|нетфликс|spotify|спотифай|youtube premium|ютуб премиум|яндекс плюс|"
                      "кинопоиск|icloud|айклауд|chatgpt|apple music|ivi|okko"),
    ("utilities", "коммунал|комуслуг|кварплат|свет |электричеств|газ |отоплен|вода |воду |воды |осби|кск|"
                  "интернет|телефон|связь|мобильн|баланс|тариф|билайн|beeline|tele2|теле2|актив|activ|kcell|"
                  "кселл|алтел|altel"),
    ("transport", "такси|яндекс го|индрайв|indrive|uber|убер|автобус|проезд|метро|маршрутк|бензин|заправ|"
                  "топлив|солярк|газ на машину|парковк|мойк|онай|шиномонтаж|автосервис|сто |штраф|поезд|"
                  "билет|самолет|авиа|машин"),
    ("food", "продукт|магазин|супермаркет|магнум|magnum|смолл|small|галмарт|рынок|рынке|базар|хлеб|молок|мяс|"
             "кури|овощ|фрукт|яйц|сахар|круп|масло|колбас|сыр |сыра|картош|рис |макарон|бакале|кафе|кофе|обед|"
             "ужин|завтрак|шаурм|шаверм|донер|бургер|пицц|перекус|столов|ресторан|фастфуд|суши|роллы|kfc|кфс|"
             "макдон|глово|glovo|wolt|вольт|доставк еды|еда|еду |еды"),
    ("housing", "аренд|квартир|ипотек|жиль|ремонт|мебел|хозтовар|порошок|посуд"),
    ("healthcare", "аптек|лекарств|таблет|врач|больниц|стоматолог|зуб|анализ|клиник|витамин|очки|линзы|медиц"),
    ("clothing", "одежд|обув|кроссовк|куртк|футболк|штан|джинс|носк|шапк|ботинк|рубашк|кофт|худи|платье"),
    ("entertainment", "кино|игр|развлеч|клуб|бар |бара|боулинг|бильярд|караоке|концерт|театр|сауна|баня|баню|"
                      "steam|стим|playstation|донат"),
    ("shopping", "покупк|wildberries|вайлдберриз|вб |ozon|озон|маркетплейс|техник|гаджет|наушник|косметик|"
                 "подар|цвет|букет|духи"),
    ("transfer_out", "маме|папе|отцу|брату|сестре|родител|семье|жене|мужу|детям|сыну|дочке|дочери|бабушк|"
                     "дедушк|другу|подруге|в долг|взаймы|одолжил"),
]
INCOME_RULES: list[tuple[str, str]] = [
    ("salary", "зарплат|зп |зэпэ|аванс|получк|оклад|расчет|преми|бонус"),
    ("freelance", "фриланс|подработ|калым|шабашк|халтур|заказ"),
    ("debt_repayment", "вернул долг|вернула долг|вернули долг|долг вернул|вернул деньги|вернули деньги"),
    ("gifts", "подарил|подарила|подарили|подарок"),
    ("transfer_in", "перевели|перевод от|скинули|пришел перевод|прислали"),
]
INCOME_HINT = re.compile(
    r" (аванс|зарплат|зп|зэпэ|получк|оклад|расчет|преми|бонус|подработ|калым|шабашк|халтур|фриланс|заработал|"
    r"заработала|доход|подарили|кэшб|кешб|продал|продала|получил|получила|пришл|перевели|скинули|прислали|"
    r"вернул\S* долг|долг вернул|вернули деньги|занял|заняла|взял в долг|взяла в долг)")
TRANSFER_VERB = re.compile(r" (перевел|перевела|перевод|перекинул|перекинула|скинул|скинула|снял|сняла|"
                           r"положил|положила|пополнил|пополнила|отложил|отложила)")

_EXP = [(c, re.compile(r"(?:^| )(?:" + r + ")")) for c, r in EXPENSE_RULES]
_INC = [(c, re.compile(r"(?:^| )(?:" + r + ")")) for c, r in INCOME_RULES]

# Подразумеваемые слова по типу кошелька (если такой кошелёк один)
TYPE_STEMS = {
    "cash": ("налич", "наличк", "налом", "нал", "кэш", "кеш", "cash"),
    "savings": ("копилк", "депозит", "сбережен", "накопит"),
    "card": ("карт",),
}
# Транслитерация названий банков
BANK_STEMS = {
    "kaspi": ("каспи", "kaspi"), "halyk": ("халык", "халик", "halyk"), "freedom": ("фридом", "freedom"),
    "jusan": ("жусан", "jusan"), "forte": ("форте", "forte"), "bcc": ("бцк", "bcc"), "home credit": ("хоум",),
    "otbasy": ("отбасы",), "eurasian": ("евразийск",),
}

# ------------------------------------------------------------------ числа (порт money/parse.js)

NW = {"ноль": 0, "один": 1, "одна": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
      "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13,
      "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18,
      "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
      "семьдесят": 70, "восемьдесят": 80, "девяносто": 90, "сто": 100, "двести": 200, "триста": 300,
      "четыреста": 400, "пятьсот": 500, "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
      "полтора": Decimal("1.5"), "полторы": Decimal("1.5"), "полтинник": 50, "сотка": 100, "сотку": 100,
      "пятихатка": 500, "пятихатку": 500}
THOUS = re.compile(r"^(тысяч[аиу]?|тыс|тыщ[аиу]?|косар[ьяей]?|косарей)$")
MILL = re.compile(r"^(миллион(а|ов)?|млн|лям(а|ов)?|ляма)$")


def _mul(w: str) -> int:
    return 1000 if THOUS.match(w) else 1_000_000 if MILL.match(w) else 0


def _can_add(cur: Decimal, v: Decimal) -> bool:
    if not cur or cur % 1:
        return False
    place = 1 if cur % 10 else 10 if cur % 100 else 100 if cur % 1000 else 1000
    return v < place


@dataclass
class Num:
    n: Decimal


def tokenize(text: str) -> list[str]:
    s = " " + str(text).lower().replace("ё", "е")
    s = re.sub(r"[   ]", " ", s).replace("₸", " тг ") + " "
    s = re.sub(r"(\d+(?:[.,]\d+)?)(?:к|k|кс)(?![а-яa-z])",
               lambda m: " " + str((Decimal(m.group(1).replace(",", ".")) * 1000).quantize(Decimal(1))) + " ", s)
    s = re.sub(r"(^|[^\d.,])(\d{1,3}(?:\.\d{3})+)(?![\d.,])", lambda m: m.group(1) + m.group(2).replace(".", ""), s)
    s = re.sub(r"(^|[^\d.,])(\d{1,3}(?: \d{3})+)(?!\d)", lambda m: m.group(1) + m.group(2).replace(" ", ""), s)
    s = re.sub(r"(\d)([а-яa-z])", r"\1 \2", s)
    s = re.sub(r"([а-яa-z])(\d)", r"\1 \2", s)
    return re.findall(r"[а-яa-z]+(?:-[а-яa-z]+)*|\d+(?:[.,]\d+)?|[+\-−–]|[,;!?\n]|\.(?!\d)", s)


def numbers(tk: list[str]) -> list:
    out: list = []
    total = cur = Decimal(0)
    has = False

    def flush():
        nonlocal total, cur, has
        if has:
            out.append(Num(total + cur))
        total = cur = Decimal(0)
        has = False

    for t in tk:
        if t[0].isdigit():
            v = Decimal(t.replace(",", "."))
            if has and not cur and total and v < total:
                cur = v
            else:
                flush()
                cur, has = v, True
            continue
        if t in NW:
            v = Decimal(NW[t])
            if has and _can_add(cur, v):
                cur += v
            elif has and not cur and total and v < total:
                cur = v
            else:
                flush()
                cur, has = v, True
            continue
        m = _mul(t)
        if m and has:
            total += (cur or 1) * m
            cur = Decimal(0)
            continue
        if m and re.match(r"^(тысяч|тыщ|косар|миллион|лям)", t):
            flush()
            total, has = Decimal(m), True
            continue
        flush()
        out.append(t)
    flush()
    return out


MONTHS = [r"^январ", r"^феврал", r"^март", r"^апрел", r"^ма[яйе]$", r"^июн", r"^июл", r"^август", r"^сентябр",
          r"^октябр", r"^ноябр", r"^декабр"]


def _month_idx(w) -> int:
    if not isinstance(w, str):
        return -1
    for i, r in enumerate(MONTHS):
        if re.match(r, w):
            return i
    return -1


STOP = set(("тенге тенги теньге тг тнг т потратил потратила потратили потрачено тратил заплатил заплатила оплатил "
            "оплатила купил купила взял взяла отдал отдала ушло ушел ушла ушли минус плюс еще и потом это всего итого "
            "примерно около где-то типа вот сумма сумму стоило стоит обошлось обошелся вышло получил получила пришел "
            "пришло пришла пришли записать запиши добавь сегодня денег деньги ну так короче перевел перевела "
            "перекинул перекинула скинул скинула снял сняла положил положила пополнил пополнила заправил заправила "
            "отложил отложила мне я").split())
LEAD = set("на за в во по для с со к у из от о об".split())
SRC_PREP = {"с", "со", "из"}
DST_PREP = {"на", "в", "во"}

# ------------------------------------------------------------------ кошельки


def wallet_stems(w: WalletRef, all_wallets: list[WalletRef]) -> list[str]:
    stems: list[str] = [a.lower().replace("ё", "е") for a in w.aliases]
    name = w.name.lower().replace("ё", "е")
    for tok in re.findall(r"[а-яa-z]+", name):
        if len(tok) >= 3:
            stems.append(tok)
    for key, alts in BANK_STEMS.items():
        if key in name:
            stems.extend(alts)
    same_type = [x for x in all_wallets if x.type == w.type]
    if len(same_type) == 1:
        stems.extend(TYPE_STEMS.get(w.type, ()))
    return list(dict.fromkeys(stems))


def _stem_match(token: str, stem: str) -> bool:
    if " " in stem:
        return False
    return token == stem if len(stem) < 4 else token.startswith(stem)


def find_wallets(words: list[str], wallets: list[WalletRef]) -> tuple[list[tuple[int, int, str | None]], set[int]]:
    """→ ([(wallet_id, позиция, роль 'src'|'dst'|None)], индексы слов, которые съели кошельки и предлоги)."""
    stems = {w.id: wallet_stems(w, wallets) for w in wallets}
    found: list[tuple[int, int, str | None]] = []
    used: set[int] = set()
    for i, tok in enumerate(words):
        if not isinstance(tok, str):
            continue
        hits = [wid for wid, ss in stems.items() if any(_stem_match(tok, s) for s in ss)]
        if len(hits) != 1:
            continue  # ни одного или неоднозначно — не угадываем
        wid = hits[0]
        if found and found[-1][0] == wid and found[-1][1] == i - 1:
            used.add(i)  # «Kaspi Gold» — два слова одного кошелька
            continue
        role = None
        j = i - 1
        if j >= 0 and isinstance(words[j], str) and words[j] in (SRC_PREP | DST_PREP):
            role = "src" if words[j] in SRC_PREP else "dst"
            used.add(j)
        elif tok.endswith(("ми", "ой", "ом", "ей")):  # творительный падеж: «наличными», «картой», «каспиком»
            role = "src"
        found.append((wid, i, role))
        used.add(i)
    return found, used


# ------------------------------------------------------------------ сборка записи


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _category(kind: str, p: str, cats: list[CategoryRef]) -> tuple[str | None, int | None]:
    # сначала свои категории владельца — по словам из названия («Кафе» → «кафе», «кафешка»)
    for c in cats:
        if c.kind == kind and c.code.startswith(("user_", "legacy_")):
            for wd in re.findall(r"[а-яa-z]+", c.name.lower().replace("ё", "е")):
                if len(wd) >= 4 and re.search(r"(?:^| )" + re.escape(wd[:5]), p):
                    return c.code, c.id
    rules = _EXP if kind == "expense" else _INC
    by_code = {c.code: c.id for c in cats if c.kind == kind}
    for code, rx in rules:
        if rx.search(p) and code in by_code:
            return code, by_code[code]
    return None, None


def _build(words: list, amount: Decimal, sign: str | None, wallets: list[WalletRef],
           cats: list[CategoryRef]) -> Draft:
    found, used = find_wallets(words, wallets)
    rest = [w for i, w in enumerate(words) if i not in used and isinstance(w, str)]
    p = " " + " ".join(w for w in words if isinstance(w, str)) + " "

    src = next((wid for wid, _, r in found if r == "src"), None)
    dst = next((wid for wid, _, r in found if r == "dst"), None)
    plain = [wid for wid, _, r in found if r is None]
    distinct = list(dict.fromkeys(wid for wid, _, _ in found))

    d = Draft(amount=amount, kind=None)
    is_transfer_verb = bool(TRANSFER_VERB.search(p))
    if len(distinct) >= 2 and (is_transfer_verb or (src and dst)):
        d.kind = "transfer"
        d.wallet_id = src or (plain[0] if plain else distinct[0])
        d.to_wallet_id = dst or next((w for w in distinct if w != d.wallet_id), None)
        if d.wallet_id == d.to_wallet_id:
            d.to_wallet_id = None
    elif len(distinct) == 1 and is_transfer_verb and dst and re.search(r" (снял|сняла|отложил|отложила|"
                                                                       r"положил|положила|пополнил|пополнила)", p):
        # «отложил 10000 в копилку», «снял 20000 на наличные» — откуда, уточним
        d.kind = "transfer"
        d.to_wallet_id = dst
    else:
        if sign == "+" or INCOME_HINT.search(p):
            d.kind = "income"
        else:
            d.kind = "expense"
        if sign == "-" and d.kind == "income":
            d.kind = "expense"
        if distinct:
            d.wallet_id = src or dst or distinct[0]

    if d.kind in ("income", "expense"):
        d.category_code, d.category_id = _category(d.kind, p, cats)

    nw = [w for w in rest if w not in STOP and not re.fullmatch(r"[+\-−–]", w)]
    while nw and nw[0] in LEAD:
        nw.pop(0)
    while nw and nw[-1] in LEAD:
        nw.pop()
    d.description = _cap(" ".join(nw)[:200])
    return d


def parse(text: str, wallets: list[WalletRef], categories: list[CategoryRef], today: date) -> list[Draft]:
    items = numbers(tokenize(text))
    on_date: date | None = None
    seq: list = []
    i = 0
    while i < len(items):
        x = items[i]
        if isinstance(x, Num) and 1 <= x.n <= 31 and x.n % 1 == 0 and i + 1 < len(items) \
                and _month_idx(items[i + 1]) >= 0:
            m = _month_idx(items[i + 1]) + 1
            y = today.year - (1 if m > today.month else 0)
            try:
                on_date = date(y, m, int(x.n))
            except ValueError:
                pass
            i += 2
            continue
        if x == "вчера":
            on_date = today - timedelta(days=1)
        elif x == "позавчера":
            on_date = today - timedelta(days=2)
        elif x == "сегодня":
            on_date = today
        else:
            seq.append(x)
        i += 1

    chunks: list[list] = [[]]
    for x in seq:
        if isinstance(x, str) and re.fullmatch(r"[,;!?\n.]", x):
            if chunks[-1]:
                chunks.append([])
        else:
            chunks[-1].append(x)

    raw: list[tuple[Decimal, list, str | None]] = []
    carry: list = []
    for ch0 in chunks:
        ch = carry + ch0
        carry = []
        if not ch:
            continue
        nums = [k for k, x in enumerate(ch) if isinstance(x, Num)]
        amts = [k for k in nums if ch[k].n >= 20] or [k for k in nums if ch[k].n > 0]
        if not amts:
            ws = [x for x in ch if isinstance(x, str) and not re.fullmatch(r"[+\-−–]", x)]
            if raw:
                raw[-1][1].extend(ws)
            else:
                carry = ch
            continue
        first_real = next((k for k, x in enumerate(ch)
                           if not (isinstance(x, str) and (re.fullmatch(r"[+\-−–]", x) or x in STOP))), 0)
        num_first = first_real == amts[0]
        segs = []
        for j, ai in enumerate(amts):
            if num_first:
                segs.append((ai if j else 0, amts[j + 1] if j + 1 < len(amts) else len(ch), ai))
            else:
                segs.append((amts[j - 1] + 1 if j else 0, ai + 1 if j + 1 < len(amts) else len(ch), ai))
        for frm, to, ai in segs:
            words: list = []
            sign = None
            for k in range(frm, to):
                x = ch[k]
                if k == ai:
                    continue
                if isinstance(x, Num):
                    words.append(str(x.n.normalize()))
                    continue
                if re.fullmatch(r"[+\-−–]", x) or x in ("плюс", "минус"):
                    nxt = ch[k + 1] if k + 1 < len(ch) else None
                    if k + 1 == ai or (isinstance(nxt, str) and nxt in STOP and k + 2 == ai):
                        sign = "+" if x in ("+", "плюс") else "-"
                    continue
                words.append(x)
            raw.append((ch[ai].n, words, sign))
    if not raw and carry:
        # суммы нет — всё равно вернём черновик, чтобы бот спросил «Сколько?»
        d = _build(carry, Decimal(0), None, wallets, categories)
        d.amount = None
        d.on_date = on_date
        return [d]

    out = []
    for amount, words, sign in raw:
        amount = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if amount <= 0:
            continue
        d = _build(words, amount, sign, wallets, categories)
        d.on_date = on_date
        out.append(d)
    return out
