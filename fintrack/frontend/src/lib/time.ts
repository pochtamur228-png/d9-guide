/** Время в часовом поясе владельца (настройка, по умолчанию Asia/Almaty), а не устройства. */
function parts(d: Date, tz: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).formatToParts(d)) {
    out[p.type] = p.value;
  }
  return out;
}

/** "YYYY-MM-DD" в поясе tz. */
export function dayKey(iso: string | Date, tz: string): string {
  const p = parts(new Date(iso), tz);
  return `${p.year}-${p.month}-${p.day}`;
}

export function fmtTime(iso: string, tz: string): string {
  const p = parts(new Date(iso), tz);
  return `${p.hour}:${p.minute}`;
}

/** Смещение пояса от UTC в минутах для момента d. */
export function offsetMinutes(d: Date, tz: string): number {
  const p = parts(d, tz);
  const asUtc = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second);
  return Math.round((asUtc - Math.floor(d.getTime() / 1000) * 1000) / 60000);
}

/** Значение для <input type="datetime-local"> в поясе tz. */
export function toInputValue(iso: string | undefined, tz: string): string {
  const p = parts(iso ? new Date(iso) : new Date(), tz);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}

/** Обратно: "YYYY-MM-DDTHH:mm" в поясе tz → ISO с правильным смещением. */
export function fromInputValue(value: string, tz: string): string {
  const [date, time] = value.split("T");
  const [y, m, d] = date.split("-").map(Number);
  const [hh, mm] = time.split(":").map(Number);
  const guess = new Date(Date.UTC(y, m - 1, d, hh, mm));
  const off = offsetMinutes(new Date(guess.getTime() - offsetMinutes(guess, tz) * 60000), tz);
  const sign = off >= 0 ? "+" : "-";
  const a = Math.abs(off);
  return `${value}:00${sign}${String(Math.floor(a / 60)).padStart(2, "0")}:${String(a % 60).padStart(2, "0")}`;
}

export function dayHeader(iso: string, tz: string): string {
  const key = dayKey(iso, tz);
  const now = new Date();
  if (key === dayKey(now, tz)) return "Сегодня";
  if (key === dayKey(new Date(now.getTime() - 864e5), tz)) return "Вчера";
  const [y, m, d] = key.split("-").map(Number);
  const months = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
  return `${d} ${months[m - 1]}${y !== Number(dayKey(now, tz).slice(0, 4)) ? ` ${y}` : ""}`;
}
