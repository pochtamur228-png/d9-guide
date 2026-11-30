import { useState } from "react";
import { Amount, Card, cx, Empty, ErrorBox, Progress, SectionTitle, Segmented, Sheet, Skeleton, WALLET_ICON } from "../components/ui";
import { TxRow } from "../components/TxRow";
import type { Dashboard as D, Insight, Period, ScoreFactor, Tx } from "../lib/api";
import { fmtMoney } from "../lib/money";
import { useLoad } from "../lib/store";

const PERIODS: { value: Period; label: string }[] = [
  { value: "day", label: "День" },
  { value: "week", label: "Неделя" },
  { value: "month", label: "Месяц" },
  { value: "year", label: "Год" },
];

export function Change({ pct, inverse }: { pct: number | null; inverse?: boolean }) {
  if (pct == null) return <span className="text-[12px] text-muted">нет данных для сравнения</span>;
  const good = inverse ? pct <= 0 : pct >= 0;
  return (
    <span className={cx("text-[12px] font-medium", good ? "text-income" : "text-expense")}>
      {pct > 0 ? "▲" : pct < 0 ? "▼" : "•"} {Math.abs(pct)}% к прошлому
    </span>
  );
}

export function Insights({ items, message }: { items: Insight[]; message: string | null }) {
  const icon = { warning: "⚠️", good: "✅", info: "💡" } as const;
  return (
    <div className="space-y-2">
      {items.map((i, n) => (
        <Card key={`${i.id}-${n}`} className="flex gap-3">
          <span aria-hidden>{icon[i.level]}</span>
          <div>
            <p className="text-[14px] font-semibold">{i.title}</p>
            <p className="text-[13px] text-muted">{i.text}</p>
          </div>
        </Card>
      ))}
      {message && <p className="px-1 text-[13px] text-muted">{message}</p>}
    </div>
  );
}

function ScoreSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { data, error } = useLoad<{ score: number | null; factors: ScoreFactor[]; method: string; disclaimer: string }>(open ? "/score" : null);
  return (
    <Sheet open={open} onClose={onClose} title="Индекс дисциплины">
      {error && <ErrorBox message={error} />}
      {!data && !error && <Skeleton className="h-40" />}
      {data && (
        <>
          <p className="mb-1 text-4xl font-bold num">{data.score ?? "—"}<span className="text-lg text-muted"> / 100</span></p>
          <p className="mb-4 text-[13px] text-muted">{data.method}</p>
          <div className="space-y-3">
            {data.factors.map((f) => (
              <div key={f.id}>
                <div className="mb-1 flex justify-between text-[14px]">
                  <span className="font-medium">{f.name}</span>
                  <span className="num text-muted">{f.value == null ? "нет данных" : `${f.points} из ${f.weight}`}</span>
                </div>
                {f.value != null && <Progress pct={f.value * 100} level={f.value >= 0.7 ? "ok" : f.value >= 0.4 ? "warn" : "danger"} />}
                <p className="mt-1 text-[12px] text-muted">{f.explanation}</p>
              </div>
            ))}
          </div>
          <p className="mt-4 rounded-xl bg-surface-2 p-3 text-[12px] text-muted">{data.disclaimer}</p>
        </>
      )}
    </Sheet>
  );
}

export function Dashboard({ onOpenTx, onGo }: { onOpenTx: (tx: Tx) => void; onGo: (tab: "transactions" | "analytics" | "goals" | "settings") => void }) {
  const [period, setPeriod] = useState<Period>("month");
  const { data: d, error, loading, reload } = useLoad<D>(`/dashboard?period=${period}`, [period]);
  const coach = useLoad<{ insights: Insight[]; message: string | null }>("/coach/insights");
  const [scoreOpen, setScoreOpen] = useState(false);

  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!d) return <div className="space-y-3"><Skeleton className="h-36" /><Skeleton className="h-24" /><Skeleton className="h-48" /></div>;

  if (!d.wallets.length) {
    return (
      <Card>
        <Empty
          icon="👛"
          title="Добро пожаловать в FINTRACK"
          text="Начните с кошельков: карта, наличные, сбережения. Укажите, сколько на них сейчас."
          action={<button className="min-h-11 rounded-xl bg-accent px-5 font-semibold text-on-accent" onClick={() => onGo("settings")}>Добавить кошелёк</button>}
        />
      </Card>
    );
  }

  const s = d.summary;
  return (
    <div className={cx(loading && "opacity-70 transition-opacity")}>
      <Card className="mb-3">
        <p className="text-[13px] text-muted">Всего на счетах</p>
        <p className="mt-1 text-[34px] font-bold leading-tight num">{fmtMoney(d.total_balance, d.currency)}</p>
        {d.reserved_for_goals !== "0.00" && (
          <p className="mt-1 text-[13px] text-muted">
            Свободно <Amount value={d.available} className="font-semibold text-fg" /> · на цели <Amount value={d.reserved_for_goals} />
          </p>
        )}
        {Object.entries(d.other_currencies).map(([cur, v]) => (
          <p key={cur} className="mt-1 text-[13px] text-muted">
            + <Amount value={v} currency={cur} /> (не пересчитывается в тенге)
          </p>
        ))}
        <div className="-mx-4 mt-4 flex gap-2 overflow-x-auto px-4 pb-1">
          {d.wallets.map((w) => (
            <div key={w.id} className="min-w-[132px] rounded-2xl bg-surface-2 p-3">
              <p className="truncate text-[12px] text-muted">
                {WALLET_ICON[w.type]} {w.name}
              </p>
              <p className="mt-1 font-semibold num">{fmtMoney(w.balance, w.currency)}</p>
            </div>
          ))}
        </div>
      </Card>

      <Segmented value={period} onChange={setPeriod} options={PERIODS} className="mb-3" />

      <div className="mb-3 grid grid-cols-2 gap-3">
        <Card>
          <p className="text-[13px] text-muted">Доходы</p>
          <p className="mt-1 text-xl font-bold text-income num">{fmtMoney(s.income)}</p>
          <Change pct={s.previous.income_change_pct} />
        </Card>
        <Card>
          <p className="text-[13px] text-muted">Расходы</p>
          <p className="mt-1 text-xl font-bold text-expense num">{fmtMoney(s.expense)}</p>
          <Change pct={s.previous.expense_change_pct} inverse />
        </Card>
        <Card>
          <p className="text-[13px] text-muted">Сбережения</p>
          <p className="mt-1 text-xl font-bold num">{fmtMoney(s.net, "KZT", { signed: true })}</p>
          <p className="text-[12px] text-muted">{s.savings_rate == null ? "нет доходов за период" : `${s.savings_rate}% дохода`}</p>
        </Card>
        <Card onClick={() => setScoreOpen(true)}>
          <p className="text-[13px] text-muted">Индекс дисциплины</p>
          <p className="mt-1 text-xl font-bold num">{d.score ?? "—"}<span className="text-sm text-muted"> / 100</span></p>
          <p className="text-[12px] text-accent">Как считается →</p>
        </Card>
      </div>

      {d.budgets.length > 0 && (
        <>
          <SectionTitle action={<button className="-my-2 min-h-11 min-w-11 px-2 text-[13px] text-accent" onClick={() => onGo("goals")}>Все</button>}>Бюджет месяца</SectionTitle>
          <Card className="space-y-3">
            {d.budgets.slice(0, 4).map((b) => (
              <div key={b.id}>
                <div className="mb-1 flex justify-between text-[14px]">
                  <span>{b.icon} {b.name}</span>
                  <span className="num text-muted">{fmtMoney(b.spent)} / {fmtMoney(b.limit)}</span>
                </div>
                <Progress pct={b.pct} level={b.level} />
              </div>
            ))}
          </Card>
        </>
      )}

      {coach.data && (coach.data.insights.length > 0 || coach.data.message) && (
        <>
          <SectionTitle>Советы</SectionTitle>
          <Insights items={coach.data.insights.slice(0, 3)} message={coach.data.message} />
        </>
      )}

      {d.goals.length > 0 && (
        <>
          <SectionTitle action={<button className="-my-2 min-h-11 min-w-11 px-2 text-[13px] text-accent" onClick={() => onGo("goals")}>Все</button>}>Цели</SectionTitle>
          <Card className="space-y-3">
            {d.goals.slice(0, 3).map((g) => (
              <div key={g.id}>
                <div className="mb-1 flex justify-between text-[14px]">
                  <span>🎯 {g.name}</span>
                  <span className="num text-muted">{g.pct}%</span>
                </div>
                <Progress pct={g.pct} />
              </div>
            ))}
          </Card>
        </>
      )}

      <SectionTitle action={<button className="-my-2 min-h-11 min-w-11 px-2 text-[13px] text-accent" onClick={() => onGo("transactions")}>Все</button>}>Последние операции</SectionTitle>
      <Card className="py-1">
        {d.recent_transactions.length === 0 ? (
          <Empty icon="🧾" title="Операций пока нет" text="Нажмите «+» внизу или напишите боту: «такси 1500»." />
        ) : (
          d.recent_transactions.map((t) => <TxRow key={t.id} tx={t} onClick={() => onOpenTx(t)} />)
        )}
      </Card>
      <ScoreSheet open={scoreOpen} onClose={() => setScoreOpen(false)} />
    </div>
  );
}
