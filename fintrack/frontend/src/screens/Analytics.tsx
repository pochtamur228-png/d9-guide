import { useMemo, useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, cx, Empty, ErrorBox, SectionTitle, Segmented, Skeleton } from "../components/ui";
import type { CategoryShare, Insight, Period, Summary } from "../lib/api";
import { compactMoney, fmtMoney, toChartNumber } from "../lib/money";
import { useLoad, useStore } from "../lib/store";
import { cssVar } from "../lib/theme";
import { Change, Insights } from "./Dashboard";

const MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];
const MONTHS_SHORT = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

function iso(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function shift(anchor: Date, period: Period, dir: number): Date {
  const d = new Date(anchor);
  if (period === "day") d.setDate(d.getDate() + dir);
  else if (period === "week") d.setDate(d.getDate() + 7 * dir);
  else if (period === "month") d.setMonth(d.getMonth() + dir, 1);
  else d.setFullYear(d.getFullYear() + dir, 0, 1);
  return d;
}

function title(s: Summary | null, period: Period, anchor: Date): string {
  if (period === "month") return `${MONTHS[anchor.getMonth()]} ${anchor.getFullYear()}`;
  if (period === "year") return `${anchor.getFullYear()} год`;
  if (period === "day") return anchor.toLocaleDateString("ru-RU", { day: "numeric", month: "long" });
  if (!s) return "неделя";
  const a = new Date(s.start), b = new Date(s.end);
  return `${a.getDate()} ${MONTHS_SHORT[a.getMonth()]} — ${b.getDate()} ${MONTHS_SHORT[b.getMonth()]}`;
}

interface Point { date: string; income: string; expense: string; net: string }
interface WalletRow { wallet_id: number; name: string; currency: string; balance: string; income: string; expense: string; transfers_in: string; transfers_out: string; adjustments: string }

function ChartTooltip({ active, payload, label, period }: { active?: boolean; payload?: { dataKey: string; payload: Record<string, string> }[]; label?: string; period: Period }) {
  if (!active || !payload?.length || !label) return null;
  const row = payload[0].payload;
  const d = new Date(label);
  const head = period === "year" ? `${MONTHS[d.getMonth()]} ${d.getFullYear()}` : d.toLocaleDateString("ru-RU", { day: "numeric", month: "long" });
  return (
    <div className="rounded-xl border border-line bg-surface px-3 py-2 text-[12px] shadow-lg">
      <p className="mb-1 font-semibold">{head}</p>
      {"balance" in row ? (
        <p className="num">Капитал: {fmtMoney(row.balance)}</p>
      ) : (
        <>
          <p className="num"><span className="mr-1 inline-block h-2 w-2 rounded-sm bg-chart-in" />Доходы: {fmtMoney(row.income)}</p>
          <p className="num"><span className="mr-1 inline-block h-2 w-2 rounded-sm bg-chart-out" />Расходы: {fmtMoney(row.expense)}</p>
        </>
      )}
    </div>
  );
}

export function Analytics() {
  const { settings } = useStore();
  const [period, setPeriod] = useState<Period>("month");
  const [anchor, setAnchor] = useState(() => new Date());
  const [catKind, setCatKind] = useState<"expense" | "income">("expense");
  const [asTable, setAsTable] = useState(false);
  const q = `period=${period}&date=${iso(anchor)}`;
  const summary = useLoad<Summary>(`/analytics/summary?${q}`, [q]);
  const series = useLoad<{ points: Point[]; bucket: string }>(`/analytics/timeseries?${q}`, [q]);
  const cats = useLoad<{ total: string; items: CategoryShare[] }>(`/analytics/categories?${q}&kind=${catKind}`, [q, catKind]);
  const balance = useLoad<{ points: { date: string; balance: string }[] }>(`/analytics/balance?${q}`, [q]);
  const wallets = useLoad<{ items: WalletRow[] }>(`/analytics/wallets?${q}`, [q]);
  const coach = useLoad<{ insights: Insight[]; message: string | null }>("/coach/insights");

  // цвета берём из темы на каждый рендер (тема могла смениться)
  const colors = useMemo(
    () => ({ in: cssVar("--c-chart-in"), out: cssVar("--c-chart-out"), grid: cssVar("--c-border"), muted: cssVar("--c-muted"), accent: cssVar("--c-accent"), surface: cssVar("--c-surface") }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [settings?.theme, document.documentElement.dataset.theme],
  );
  const s = summary.data;
  const isFuture = shift(anchor, period, 1) > new Date();
  const chartData = (series.data?.points ?? []).map((p) => ({ ...p, inN: toChartNumber(p.income), outN: toChartNumber(p.expense) }));
  const hasFlows = chartData.some((p) => p.inN || p.outN);
  const tickDate = (v: string) => {
    const d = new Date(v);
    return period === "year" ? MONTHS_SHORT[d.getMonth()] : String(d.getDate());
  };

  return (
    <div>
      <Segmented value={period} onChange={(p) => { setPeriod(p); setAnchor(new Date()); }} className="mb-3"
        options={[{ value: "day", label: "День" }, { value: "week", label: "Неделя" }, { value: "month", label: "Месяц" }, { value: "year", label: "Год" }]} />
      <div className="mb-3 flex items-center justify-between">
        <button className="min-h-11 min-w-11 rounded-xl text-xl text-accent" onClick={() => setAnchor(shift(anchor, period, -1))} aria-label="Предыдущий период">‹</button>
        <p className="font-semibold capitalize">{title(s, period, anchor)}</p>
        <button className="min-h-11 min-w-11 rounded-xl text-xl text-accent disabled:opacity-30" disabled={isFuture} onClick={() => setAnchor(shift(anchor, period, 1))} aria-label="Следующий период">›</button>
      </div>

      {summary.error && <ErrorBox message={summary.error} onRetry={summary.reload} />}
      {!s ? (
        <Skeleton className="h-40" />
      ) : (
        <div className="grid grid-cols-2 gap-3">
          <Card>
            <p className="text-[13px] text-muted">Доходы</p>
            <p className="mt-1 text-lg font-bold text-income num">{fmtMoney(s.income)}</p>
            <Change pct={s.previous.income_change_pct} />
          </Card>
          <Card>
            <p className="text-[13px] text-muted">Расходы</p>
            <p className="mt-1 text-lg font-bold text-expense num">{fmtMoney(s.expense)}</p>
            <Change pct={s.previous.expense_change_pct} inverse />
          </Card>
          <Card>
            <p className="text-[13px] text-muted">Итог</p>
            <p className="mt-1 text-lg font-bold num">{fmtMoney(s.net, "KZT", { signed: true })}</p>
            <p className="text-[12px] text-muted">Норма сбережений: {s.savings_rate == null ? "—" : `${s.savings_rate}%`}</p>
          </Card>
          <Card>
            <p className="text-[13px] text-muted">В среднем в день</p>
            <p className="mt-1 text-lg font-bold num">{s.avg_daily_expense ? fmtMoney(s.avg_daily_expense) : "—"}</p>
            <p className="text-[12px] text-muted">за {s.days_elapsed} дн.</p>
          </Card>
          <Card className="col-span-2 space-y-1 text-[14px]">
            <p className="flex justify-between gap-3"><span className="text-muted">Крупнейшая трата</span><span className="num text-right">{s.largest_expense ? `${fmtMoney(s.largest_expense.amount)}${s.largest_expense.description ? " · " + s.largest_expense.description : ""}` : "—"}</span></p>
            <p className="flex justify-between gap-3"><span className="text-muted">Самая затратная категория</span><span className="text-right">{s.top_category ? `${s.top_category.icon} ${s.top_category.name}` : "—"}</span></p>
            <p className="flex justify-between gap-3"><span className="text-muted">Прошлый период</span><span className="num text-right">{fmtMoney(s.previous.income)} / {fmtMoney(s.previous.expense)}</span></p>
            {s.adjustments !== "0.00" && <p className="flex justify-between gap-3"><span className="text-muted">Корректировки (не в расходах)</span><span className="num">{fmtMoney(s.adjustments, "KZT", { signed: true })}</span></p>}
            <p className="pt-1 text-[12px] text-muted">Переводы между своими кошельками в доходы и расходы не входят.</p>
          </Card>
        </div>
      )}

      {period !== "day" && (
        <>
          <SectionTitle action={<button className="-my-2 min-h-11 min-w-11 px-2 text-[13px] text-accent" onClick={() => setAsTable((v) => !v)}>{asTable ? "График" : "Таблицей"}</button>}>
            Доходы и расходы
          </SectionTitle>
          <Card>
            {!series.data ? <Skeleton className="h-48" /> : !hasFlows ? (
              <Empty icon="📊" title="Нет операций за период" />
            ) : asTable ? (
              <table className="w-full text-[13px]">
                <thead><tr className="text-muted"><th className="py-1 text-left font-medium">Дата</th><th className="text-right font-medium">Доходы</th><th className="text-right font-medium">Расходы</th></tr></thead>
                <tbody>
                  {chartData.filter((p) => p.inN || p.outN).map((p) => (
                    <tr key={p.date} className="border-t border-line"><td className="py-1.5">{tickDate(p.date)} {period === "year" ? "" : MONTHS_SHORT[new Date(p.date).getMonth()]}</td><td className="text-right num">{fmtMoney(p.income)}</td><td className="text-right num">{fmtMoney(p.expense)}</td></tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <>
                <div className="mb-2 flex gap-4 text-[12px] text-muted" aria-hidden>
                  <span><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-chart-in" />Доходы</span>
                  <span><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-chart-out" />Расходы</span>
                </div>
                <div className="h-52" role="img" aria-label="График доходов и расходов по датам. Есть табличный вид.">
                  <ResponsiveContainer>
                    <BarChart data={chartData} barGap={2} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
                      <CartesianGrid vertical={false} stroke={colors.grid} strokeDasharray="0" />
                      <XAxis dataKey="date" tickFormatter={tickDate} tick={{ fill: colors.muted, fontSize: 11 }} axisLine={false} tickLine={false} interval="preserveStartEnd" minTickGap={8} />
                      <YAxis tickFormatter={(v: number) => compactMoney(String(v))} tick={{ fill: colors.muted, fontSize: 11 }} axisLine={false} tickLine={false} width={52} />
                      <Tooltip cursor={{ fill: colors.grid, opacity: 0.4 }} content={<ChartTooltip period={period} />} />
                      <Bar dataKey="inN" fill={colors.in} radius={[4, 4, 0, 0]} maxBarSize={14} isAnimationActive={false} />
                      <Bar dataKey="outN" fill={colors.out} radius={[4, 4, 0, 0]} maxBarSize={14} isAnimationActive={false} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </>
            )}
          </Card>
        </>
      )}

      <SectionTitle>По категориям</SectionTitle>
      <Segmented value={catKind} onChange={setCatKind} className="mb-2" options={[{ value: "expense", label: "Расходы" }, { value: "income", label: "Доходы" }]} />
      <Card>
        {!cats.data ? <Skeleton className="h-32" /> : cats.data.items.length === 0 ? (
          <Empty icon="🏷" title="Нет данных за период" />
        ) : (
          <ul className="space-y-3">
            {cats.data.items.map((c) => (
              <li key={c.category_id}>
                <div className="mb-1 flex justify-between gap-2 text-[14px]">
                  <span className="truncate">{c.icon} {c.name} <span className="text-muted">· {c.count}</span></span>
                  <span className="num shrink-0">{fmtMoney(c.amount)} <span className="text-muted">{c.share_pct}%</span></span>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-surface-2">
                  <div className={cx("h-full rounded-full", catKind === "expense" ? "bg-chart-out" : "bg-chart-in")} style={{ width: `${Math.max(2, c.share_pct)}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {period !== "day" && (
        <>
          <SectionTitle>Динамика капитала</SectionTitle>
          <Card>
            {!balance.data ? <Skeleton className="h-40" /> : balance.data.points.length < 2 ? (
              <Empty icon="📈" title="Мало точек для графика" text="Нужно хотя бы два дня в периоде." />
            ) : (
              <div className="h-44" role="img" aria-label={`Капитал на конец периода: ${fmtMoney(balance.data.points[balance.data.points.length - 1].balance)}`}>
                <ResponsiveContainer>
                  <AreaChart data={balance.data.points.map((p) => ({ ...p, v: toChartNumber(p.balance) }))} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
                    <CartesianGrid vertical={false} stroke={colors.grid} />
                    <XAxis dataKey="date" tickFormatter={tickDate} tick={{ fill: colors.muted, fontSize: 11 }} axisLine={false} tickLine={false} minTickGap={12} />
                    <YAxis tickFormatter={(v: number) => compactMoney(String(v))} tick={{ fill: colors.muted, fontSize: 11 }} axisLine={false} tickLine={false} width={52} domain={["auto", "auto"]} />
                    <Tooltip cursor={{ stroke: colors.muted, strokeWidth: 1 }} content={<ChartTooltip period={period} />} />
                    <Area type="monotone" dataKey="v" stroke={colors.accent} strokeWidth={2} fill={colors.accent} fillOpacity={0.12} isAnimationActive={false} activeDot={{ r: 4, stroke: colors.surface, strokeWidth: 2 }} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>
        </>
      )}

      <SectionTitle>Кошельки</SectionTitle>
      <Card className="overflow-x-auto">
        {!wallets.data ? <Skeleton className="h-24" /> : wallets.data.items.length === 0 ? <Empty icon="👛" title="Кошельков нет" /> : (
          <table className="w-full min-w-[320px] text-[13px]">
            <thead><tr className="text-muted"><th className="py-1 text-left font-medium">Кошелёк</th><th className="text-right font-medium">Приход</th><th className="text-right font-medium">Расход</th><th className="text-right font-medium">Остаток</th></tr></thead>
            <tbody>
              {wallets.data.items.map((w) => {
                const inflow = (BigInt(w.income.replace(".", "")) + BigInt(w.transfers_in.replace(".", ""))).toString();
                const outflow = (BigInt(w.expense.replace(".", "")) + BigInt(w.transfers_out.replace(".", ""))).toString();
                const fromMinor = (m: string) => (m.length > 2 ? `${m.slice(0, -2)}.${m.slice(-2)}` : `0.${m.padStart(2, "0")}`);
                return (
                  <tr key={w.wallet_id} className="border-t border-line">
                    <td className="py-1.5 pr-2">{w.name}</td>
                    <td className="text-right num">{fmtMoney(fromMinor(inflow), w.currency)}</td>
                    <td className="text-right num">{fmtMoney(fromMinor(outflow), w.currency)}</td>
                    <td className="text-right font-semibold num">{fmtMoney(w.balance, w.currency)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <p className="mt-2 text-[12px] text-muted">Приход и расход по кошельку включают переводы между своими кошельками.</p>
      </Card>

      <SectionTitle>Советы</SectionTitle>
      {coach.data ? <Insights items={coach.data.insights} message={coach.data.message} /> : <Skeleton className="h-20" />}
    </div>
  );
}
