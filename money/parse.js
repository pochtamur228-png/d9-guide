/* Кошелёк — разбор фраз вроде «1000 тенге такси», «70 тысяч аванс», «вчера 2к обед по работе».
 * Работает и с цифрами, и с числами словами («две тысячи пятьсот»), понимает несколько записей
 * в одной фразе («1000 такси, 500 кофе» или без запятых, как надиктовывает iPhone).
 * Результат: [{a: сумма, k: вид, c: категория, n: заметка, w: 1 если по работе, t: время}]
 *   k: out — расход, in — доход, save — в копилку, take — из копилки, back — вернули с работы,
 *      fix — сверка (a = сколько реально в кошельке).
 */
(function (root) {
  "use strict";

  /* ---------- категории ---------- */
  // ключевые слова — начала слов (ищутся с начала слова), порядок важен: первая подходящая побеждает
  const CATS = [
    // расходы
    {id: "smoke", k: "out", e: "🚬", l: "Сигареты и алкоголь", re: "сигарет|сиги |сижки|вейп|табак|кальян|пиво|пива|пивк|алкогол|водк|вино |вина |коньяк|виски|айкос|iqos|стики|стиков"},
    {id: "cafe", k: "out", e: "☕", l: "Кафе и перекусы", re: "кафе|кофе|обед|ужин|завтрак|шаурм|шаверм|донер|бургер|пицц|перекус|столов|ресторан|фастфуд|фаст-фуд|самс|лаваш|чай |чаю|ланч|суши|роллы|kfc|кфс|макдон|бургер|глово|wolt|вольт|доставк|чипс|сок |сока|энергетик|газировк|кола|шоколад|морожен|булочк|выпечк|хот-дог|хотдог"},
    {id: "food", k: "out", e: "🛒", l: "Продукты", re: "продукт|магазин|супермаркет|магнум|смолл|small|галмарт|рынок|рынке|базар|хлеб|молок|мяс|кури|овощ|фрукт|яйц|вода |воды|воду|сахар|круп|масло|колбас|сыр |сыра|картош|рис |макарон|бакале"},
    {id: "fun", k: "out", e: "🎮", l: "Развлечения", re: "кино|игр|развлеч|подписк|netflix|нетфликс|youtube|ютуб|spotify|спотифай|steam|стим|playstation|плейстейшн|клуб|бар |бара|боулинг|бильярд|караоке|концерт|донат|сауна|баня|баню"},
    {id: "transport", k: "out", e: "🚕", l: "Транспорт", re: "такси|яндекс|индрайв|indrive|indriver|uber|убер|автобус|проезд|метро|маршрутк|бензин|заправк|топлив|солярк|парковк|мойк|онай|машин|шиномонтаж|автосервис|сто |штраф|поезд|билет|самолет|авиа"},
    {id: "home", k: "out", e: "🏠", l: "Жильё и быт", re: "аренд|квартир|коммунал|комуслуг|свет |электричеств|газ |отоплен|кварплат|кск|осби|хозтовар|порошок|мыло|шампун|посуд|ремонт|мебел"},
    {id: "phone", k: "out", e: "📱", l: "Связь и интернет", re: "телефон|связь|интернет|баланс|тариф|мобильн|билайн|beeline|tele2|теле2|теле 2|актив|activ|kcell|кселл|алтел|altel|сим-карт|симк"},
    {id: "health", k: "out", e: "💊", l: "Здоровье", re: "аптек|лекарств|таблет|врач|больниц|стоматолог|зуб|анализ|клиник|витамин|очки|линзы"},
    {id: "self", k: "out", e: "💇", l: "Уход за собой", re: "стрижк|подстриг|парикмах|барбер|салон|маникюр|космет|духи|дезодорант|бритв|зубн"},
    {id: "clothes", k: "out", e: "👕", l: "Одежда и обувь", re: "одежд|обув|кроссовк|куртк|футболк|штан|джинс|носк|шапк|ботинк|рубашк|кофт|худи|трусы|перчатк"},
    {id: "gift", k: "out", e: "🎁", l: "Подарки", re: "подар|цвет|букет"},
    {id: "help", k: "out", e: "👪", l: "Семье и помощь", re: "маме|маму|папе|отцу|брату|сестре|родител|семье|жене|мужу|детям|ребенк|сыну|дочке|дочери|бабушк|дедушк|садик|школ|сбор|милостын|мечет|церк"},
    {id: "lend", k: "out", e: "🤝", l: "Дал в долг"},
    {id: "other", k: "out", e: "📦", l: "Прочее"},
    // доходы
    {id: "salary", k: "in", e: "💼", l: "Зарплата", re: "зарплат|зп |зэпэ|аванс|получк|оклад|расчет"},
    {id: "bonus", k: "in", e: "🏆", l: "Премия", re: "преми|бонус|тринадцат"},
    {id: "side", k: "in", e: "🔧", l: "Подработка", re: "подработ|калым|шабашк|халтур|фриланс|заказ"},
    {id: "giftin", k: "in", e: "🎁", l: "Подарили", re: "подарил|подарок"},
    {id: "sell", k: "in", e: "🏷️", l: "Продал", re: "продал"},
    {id: "debtback", k: "in", e: "🤝", l: "Вернули долг"},
    {id: "borrow", k: "in", e: "🏦", l: "Взял в долг"},
    {id: "otherin", k: "in", e: "💰", l: "Другой доход"},
  ];
  for (const c of CATS) if (c.re) c.rx = new RegExp("(?:^| )(?:" + c.re + ")");

  /* ---------- числа ---------- */
  const NW = {ноль: 0, один: 1, одна: 1, одну: 1, два: 2, две: 2, три: 3, четыре: 4, пять: 5, шесть: 6, семь: 7, восемь: 8, девять: 9,
    десять: 10, одиннадцать: 11, двенадцать: 12, тринадцать: 13, четырнадцать: 14, пятнадцать: 15, шестнадцать: 16, семнадцать: 17,
    восемнадцать: 18, девятнадцать: 19, двадцать: 20, тридцать: 30, сорок: 40, пятьдесят: 50, шестьдесят: 60, семьдесят: 70,
    восемьдесят: 80, девяносто: 90, сто: 100, двести: 200, триста: 300, четыреста: 400, пятьсот: 500, шестьсот: 600, семьсот: 700,
    восемьсот: 800, девятьсот: 900, полтора: 1.5, полторы: 1.5, полтинник: 50, сотка: 100, сотку: 100, пятихатка: 500, пятихатку: 500};
  const THOUS = /^(тысяч[аиу]?|тыс|тыщ[аиу]?|косар[ьяей]?|косарей)$/, MILL = /^(миллион(а|ов)?|млн|лям(а|ов)?|ляма)$/;
  const mul = w => THOUS.test(w) ? 1e3 : MILL.test(w) ? 1e6 : 0;
  // можно ли прибавить слово-число к уже набранному: «двадцать» + «пять», «пятьсот» + «двадцать»
  const canAdd = (cur, v) => {
    if (!cur || cur % 1) return false;
    const place = cur % 10 ? 1 : cur % 100 ? 10 : cur % 1000 ? 100 : 1000;
    return v < place;
  };

  function tokenize(text) {
    let s = " " + String(text).toLowerCase().replace(/ё/g, "е").replace(/[   ]/g, " ").replace(/₸/g, " тг ") + " ";
    // 2к, 1,5к, 70k → 2000, 1500, 70000 (только слитно: «500 к врачу» — это не тысячи)
    s = s.replace(/(\d+(?:[.,]\d+)?)(?:к|k|кс)(?![а-яa-z])/g, (m, x) => " " + Math.round(parseFloat(x.replace(",", ".")) * 1000) + " ");
    // 1.000 → 1000 (точка как разделитель тысяч)
    s = s.replace(/(^|[^\d.,])(\d{1,3}(?:\.\d{3})+)(?![\d.,])/g, (m, p, x) => p + x.replace(/\./g, ""));
    // 70 000 → 70000, 1 500 000 → 1500000
    s = s.replace(/(^|[^\d.,])(\d{1,3}(?: \d{3})+)(?!\d)/g, (m, p, x) => p + x.replace(/ /g, ""));
    // 1000тг → 1000 тг, тг1000 → тг 1000
    s = s.replace(/(\d)([а-яa-z])/g, "$1 $2").replace(/([а-яa-z])(\d)/g, "$1 $2");
    return s.match(/[а-яa-z]+(?:-[а-яa-z]+)*|\d+(?:[.,]\d+)?|[+\-−–]|[,;!?\n]|\.(?!\d)/g) || [];
  }

  // слова-числа и множители → объекты {n}, остальное — строки
  function numbers(tk) {
    const out = [];
    let total = 0, cur = 0, has = false, digits = false;
    const flush = () => { if (has) out.push({n: total + cur, d: digits}); total = 0; cur = 0; has = false; digits = false; };
    for (const t of tk) {
      if (/^\d/.test(t)) {
        const v = parseFloat(t.replace(",", "."));
        if (has && !cur && total && v < total) cur = v;          // «2 тысячи 500»
        else { flush(); cur = v; has = true; }
        digits = true;
        continue;
      }
      if (Object.prototype.hasOwnProperty.call(NW, t)) {
        const v = NW[t];
        if (has && canAdd(cur, v)) cur += v;
        else if (has && !cur && total && v < total) cur = v;     // «тысяча двести»
        else { flush(); cur = v; has = true; }
        continue;
      }
      const m = mul(t);
      if (m && has) { total += (cur || 1) * m; cur = 0; continue; }
      if (m && /^(тысяч|тыщ|косар|миллион|лям)/.test(t)) { flush(); total = m; has = true; continue; }   // «тысяча такси»
      flush();
      out.push(t);
    }
    flush();
    return out;
  }

  const MONTHS = [/^январ/, /^феврал/, /^март/, /^апрел/, /^ма[яйе]$/, /^июн/, /^июл/, /^август/, /^сентябр/, /^октябр/, /^ноябр/, /^декабр/];
  const monthIdx = w => typeof w === "string" ? MONTHS.findIndex(r => r.test(w)) : -1;

  const STOP = new Set(("тенге тенги теньге тг тнг тгшек т потратил потратила потратили потрачено тратил заплатил заплатила оплатил оплатила " +
    "купил купила взял взяла отдал отдала ушло ушел ушла ушли минус плюс еще ещё и потом это всего итого примерно около где-то типа вот " +
    "сумма сумму стоило стоит обошлось обошелся вышло получил получила пришел пришло пришла пришли записать запиши добавь сегодня денег деньги рублей " +
    "ну так короче").split(" "));
  const LEAD = new Set("на за в во по для с со к у из от о об".split(" "));

  function cap(s) { return s ? s[0].toUpperCase() + s.slice(1) : s; }

  // один фрагмент: слова + сумма → запись
  function build(words, amount, sign, force) {
    const p = " " + words.join(" ") + " ";
    const has = re => re.test(p);
    let k = "out", c = null, w = 0;
    const kill = [];   // фразы, которые не нужны в заметке
    const rm = re => { kill.push(re); };

    if (has(/ (в кошельке|на руках|в наличии|наличкой осталось|осталось в кошельке|сверка|сверить) /)) { k = "fix"; rm(/ (в кошельке|на руках|в наличии|наличкой|осталось|сверка|сверить) /g); }
    else if (has(/ из копилк/)) { k = "take"; rm(/ (взял|взяла|снял|сняла|достал|достала)? ?из копилк\S*/g); }
    else if (has(/ (отложил|отложила|отложить|копилк|в копилку|накопил|сберег)/)) { k = "save"; rm(/ (отложил\S*|отложить|в копилку|копилк\S*|накопил\S*|сберег\S*)/g); }
    else if (has(/ (компенсац|возмест|возмещ)/) || has(/ вернули .*(работ|начальн|шеф|фирм|компан|контор|офис)/) || has(/ (работ|начальн|шеф|фирм|компан|контор|офис)\S* .*вернул/)) {
      k = "back"; rm(/ (вернули|вернул|отдали|компенсац\S*|возмест\S*|возмещ\S*|с работы|на работе|начальник|начальство|шеф|фирма|компания|контора|офис)/g);
    }
    else if (has(/ (дал|дала|дали) (в долг|взаймы|в займ)/) || (has(/ одолжил/) && !has(/ одолжил\S* у /))) { k = "out"; c = "lend"; rm(/ (дал|дала|дали) (в долг|взаймы|в займ)| одолжил\S*/g); }
    else if (has(/ (занял|заняла|взял в долг|взяла в долг|одолжил\S* у)/)) { k = "in"; c = "borrow"; rm(/ (занял\S*|взял\S* в долг|одолжил\S*)/g); }
    else if (has(/ (вернул\S* долг|долг вернул\S*)/)) { k = "in"; c = "debtback"; rm(/ (вернул\S*|долг)/g); }
    else if (sign === "+" || has(/ (аванс|зарплат|зп|зэпэ|получк|оклад|расчет|преми|бонус|подработ|калым|шабашк|халтур|фриланс|заработал|заработала|доход|подарили|кэшб|кешб|продал|продала)/)) { k = "in"; }
    if (sign === "-" && k === "in") k = "out";

    if ((k === "out" && c !== "lend") && (force || has(/ (по работе|для работы|рабоч|за сч[её]т (фирм|компан|работ|контор|офис|начальств)|для офиса|для фирмы|для компании|под отчет|служебн|на работу купил)/))) {
      w = 1;
      rm(/ (по работе|для работы|за сч[её]т \S+|для офиса|для фирмы|для компании|под отчет|служебн\S*|рабоч\S*)/g);
    }
    if (!c && (k === "out" || k === "in")) {
      const hit = CATS.find(x => x.k === k && x.rx && x.rx.test(p));
      c = hit ? hit.id : (k === "out" ? "other" : "otherin");
    }

    let q = p;
    for (const re of kill) q = q.replace(re, " ");
    let nw = q.split(" ").filter(x => x && !STOP.has(x) && !/^[+\-−–]$/.test(x));
    while (nw.length && LEAD.has(nw[0])) nw.shift();
    while (nw.length && LEAD.has(nw[nw.length - 1])) nw.pop();
    const n = cap(nw.join(" ").slice(0, 80));
    return {a: Math.round(amount), k, c, n, w};
  }

  /** text → массив записей; force — «по работе» включено вручную; now — для тестов */
  function parse(text, force, now) {
    now = now || Date.now();
    const items = numbers(tokenize(text));
    // даты: «вчера», «позавчера», «5 ноября»
    let date = null;
    const seq = [];
    for (let i = 0; i < items.length; i++) {
      const x = items[i];
      if (typeof x === "object" && x.n >= 1 && x.n <= 31 && x.n % 1 === 0 && monthIdx(items[i + 1]) >= 0) {
        const d = new Date(now), m = monthIdx(items[i + 1]);
        let y = d.getFullYear();
        if (m > d.getMonth()) y--;   // «28 декабря» в январе — это прошлый год
        const t = new Date(y, m, x.n, d.getHours(), d.getMinutes()).getTime();
        date = t; i++; continue;
      }
      if (x === "вчера") { date = now - 864e5; continue; }
      if (x === "позавчера") { date = now - 2 * 864e5; continue; }
      seq.push(x);
    }
    // фрагменты по знакам препинания
    const chunks = [[]];
    for (const x of seq) {
      if (typeof x === "string" && /^[,;!?\n.]$/.test(x)) { if (chunks[chunks.length - 1].length) chunks.push([]); }
      else chunks[chunks.length - 1].push(x);
    }
    const res = [];
    let carry = [];   // слова без суммы перед следующим фрагментом
    for (const ch0 of chunks) {
      const ch = carry.concat(ch0); carry = [];
      if (!ch.length) continue;
      const nums = ch.map((x, i) => typeof x === "object" ? i : -1).filter(i => i >= 0);
      // суммы меньше 20 ₸ не бывает — это «2 кофе», «1 пачка»; но если число одно — берём его
      let amts = nums.filter(i => ch[i].n >= 20);
      if (!amts.length) amts = nums.filter(i => ch[i].n > 0);
      if (!amts.length) {
        const ws = ch.filter(x => typeof x === "string" && !/^[+\-−–]$/.test(x));
        if (res.length) res[res.length - 1].extra.push(...ws); else carry = ch;
        continue;
      }
      const firstReal = ch.findIndex(x => !(typeof x === "string" && (/^[+\-−–]$/.test(x) || STOP.has(x))));
      const numFirst = firstReal === amts[0];
      const segs = [];
      if (numFirst) {
        amts.forEach((ai, j) => segs.push({from: j ? ai : 0, to: j + 1 < amts.length ? amts[j + 1] : ch.length, ai}));
      } else {
        amts.forEach((ai, j) => segs.push({from: j ? amts[j - 1] + 1 : 0, to: j + 1 < amts.length ? ai + 1 : ch.length, ai}));
      }
      for (const sg of segs) {
        const words = [];
        let sign = null;
        for (let i = sg.from; i < sg.to; i++) {
          const x = ch[i];
          if (i === sg.ai) continue;
          if (typeof x === "object") { words.push(String(x.n)); continue; }   // мелкие числа остаются в заметке
          if (/^[+\-−–]$/.test(x) || x === "плюс" || x === "минус") {
            // знак действует, только если стоит прямо перед суммой
            const nxt = ch[i + 1];
            if (i + 1 === sg.ai || (typeof nxt === "string" && STOP.has(nxt) && i + 2 === sg.ai)) sign = (x === "+" || x === "плюс") ? "+" : "-";
            continue;
          }
          words.push(x);
        }
        res.push({amount: ch[sg.ai].n, words, sign, extra: []});
      }
    }
    return res.map(r => {
      const e = build(r.words.concat(r.extra), r.amount, r.sign, force);
      if (date) e.t = date;
      return e;
    }).filter(e => e.a > 0);
  }

  const api = {parse, CATS, tokenize, numbers};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.MoneyParse = api;
})(typeof self !== "undefined" ? self : this);
