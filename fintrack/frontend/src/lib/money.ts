/** Деньги приходят с API строками "4500.00". Для показа — только строковые операции, без float. */
const SIGN: Record<string, string> = { KZT: "₸", USD: "$", EUR: "€", RUB: "₽" };
const NBSP = " ";

export function fmtMoney(value: string | null | undefined, currency = "KZT", opts: { signed?: boolean } = {}): string {
  if (value == null || value === "") return "—";
  let s = String(value).trim();
  let neg = false;
  if (s.startsWith("-")) {
    neg = true;
    s = s.slice(1);
  }
  const [intPart, frac = "00"] = s.split(".");
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
  const tail = frac.padEnd(2, "0").slice(0, 2);
  const body = tail === "00" ? grouped : `${grouped},${tail}`;
  const isZero = /^0+$/.test(intPart) && /^0*$/.test(tail);
  const sign = neg && !isZero ? "−" : opts.signed && !isZero ? "+" : "";
  return `${sign}${body}${NBSP}${SIGN[currency] ?? currency}`;
}

/** Нормализует пользовательский ввод: "4 500,5" → "4500.5". Возвращает null, если это не сумма. */
export function normalizeAmount(input: string, allowNegative = false): string | null {
  let s = input.replace(/[\s ₸]/g, "").replace(",", ".");
  if (allowNegative && s.startsWith("−")) s = "-" + s.slice(1);
  const re = allowNegative ? /^-?\d+(\.\d{1,2})?$/ : /^\d+(\.\d{1,2})?$/;
  if (!re.test(s)) return null;
  if (/^-?0+(\.0+)?$/.test(s)) return null;
  return s;
}

/** Только для графиков (Recharts требует числа). Суммы не считаем во float — только рисуем. */
export function toChartNumber(value: string): number {
  return Number(value);
}

export function isNegative(value: string): boolean {
  return value.trim().startsWith("-") && !/^-0+(\.0+)?$/.test(value.trim());
}

export function compactMoney(value: string): string {
  const n = Math.abs(Number(value));
  const sign = isNegative(value) ? "−" : "";
  if (n >= 1_000_000) return `${sign}${(n / 1_000_000).toFixed(1).replace(".0", "")}${NBSP}млн`;
  if (n >= 1_000) return `${sign}${Math.round(n / 1_000)}${NBSP}тыс`;
  return `${sign}${Math.round(n)}`;
}
