import { useState } from "react";
import { Button, Card, cx, Empty, ErrorBox, Field, inputCls, Progress, SectionTitle, Segmented, Sheet, Skeleton } from "../components/ui";
import { api, ApiError, type BudgetItem, type Goal } from "../lib/api";
import { fmtMoney, normalizeAmount } from "../lib/money";
import { useLoad, useStore } from "../lib/store";
import { confirmDialog, haptic } from "../lib/telegram";

const MONTHS = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];

function useAction(onDone: (msg: string) => void) {
  const { bump } = useStore();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(fn: () => Promise<unknown>, msg: string, close?: () => void) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      haptic("success");
      bump();
      onDone(msg);
      close?.();
    } catch (e) {
      haptic("error");
      setError(e instanceof ApiError ? e.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, setError, run };
}

// ---------------------------------------------------------------- цели

function GoalForm({ goal, onClose, onDone }: { goal: Goal | null; onClose: () => void; onDone: (m: string) => void }) {
  const [name, setName] = useState(goal?.name ?? "");
  const [target, setTarget] = useState(goal ? goal.target.replace(/\.00$/, "") : "");
  const [date, setDate] = useState(goal?.target_date ?? "");
  const { busy, error, run } = useAction(onDone);
  const amount = normalizeAmount(target);
  const ok = name.trim() && amount && !busy;
  const save = () =>
    run(
      () =>
        goal
          ? api(`/goals/${goal.id}`, { method: "PATCH", body: { name: name.trim(), target: amount, target_date: date || null, clear_target_date: !date } })
          : api("/goals", { method: "POST", body: { name: name.trim(), target: amount, target_date: date || null } }),
      goal ? "Цель обновлена" : "Цель создана",
      onClose,
    );
  return (
    <Sheet open onClose={onClose} title={goal ? "Изменить цель" : "Новая цель"}>
      <Field label="Название"><input className={inputCls} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} placeholder="Например, ноутбук" /></Field>
      <Field label="Сколько нужно, ₸"><input className={inputCls} inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} /></Field>
      <Field label="К какой дате" hint="Необязательно. С датой посчитаю, сколько откладывать в месяц."><input type="date" className={inputCls} value={date} onChange={(e) => setDate(e.target.value)} /></Field>
      {error && <p className="mb-3 text-sm text-expense" role="alert">{error}</p>}
      <Button className="w-full" disabled={!ok} onClick={save}>{busy ? "Сохраняю…" : "Сохранить"}</Button>
    </Sheet>
  );
}

function ContributionForm({ goal, withdraw, onClose, onDone }: { goal: Goal; withdraw: boolean; onClose: () => void; onDone: (m: string) => void }) {
  const { activeWallets } = useStore();
  const options = withdraw
    ? goal.wallets.map((w) => ({ id: w.wallet_id, label: `${w.name} · отложено ${fmtMoney(w.amount)}` }))
    : activeWallets
        .filter((w) => w.currency === goal.currency)
        .sort((a, b) => Number(b.type === "savings") - Number(a.type === "savings"))
        .map((w) => ({ id: w.id, label: `${w.name} · ${fmtMoney(w.current_balance, w.currency)}` }));
  const [walletId, setWalletId] = useState<number | "">(options[0]?.id ?? "");
  const [amount, setAmount] = useState("");
  const { busy, error, run } = useAction(onDone);
  const a = normalizeAmount(amount);
  const save = () =>
    run(
      () => api(`/goals/${goal.id}/contributions`, { method: "POST", body: { wallet_id: walletId, amount: withdraw ? `-${a}` : a } }),
      withdraw ? "Резерв снят" : "Отложено",
      onClose,
    );
  return (
    <Sheet open onClose={onClose} title={withdraw ? `Снять с цели «${goal.name}»` : `Отложить на «${goal.name}»`}>
      <p className="mb-3 text-[13px] text-muted">
        {withdraw
          ? "Деньги остаются на кошельке, просто перестают считаться отложенными."
          : "Деньги остаются на кошельке и помечаются как отложенные. Это не расход. Чтобы физически переложить их на сберегательный счёт, сделайте перевод."}
      </p>
      {!options.length ? (
        <p className="text-sm text-muted">{withdraw ? "На этой цели ничего не отложено." : `Нет активных кошельков в ${goal.currency}.`}</p>
      ) : (
        <>
          <Field label="Кошелёк">
            <select className={inputCls} value={walletId} onChange={(e) => setWalletId(Number(e.target.value))}>
              {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          </Field>
          <Field label="Сумма, ₸"><input className={inputCls} inputMode="decimal" autoFocus value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
          {error && <p className="mb-3 text-sm text-expense" role="alert">{error}</p>}
          <Button className="w-full" disabled={!a || walletId === "" || busy} onClick={save}>{busy ? "Сохраняю…" : withdraw ? "Снять" : "Отложить"}</Button>
        </>
      )}
    </Sheet>
  );
}

function GoalsPanel({ onDone }: { onDone: (m: string) => void }) {
  const { data, error, reload } = useLoad<{ items: Goal[]; overcommitted: { wallet_id: number; name: string; reserved: string; balance: string }[] }>("/goals");
  const [edit, setEdit] = useState<Goal | null | "new">(null);
  const [contrib, setContrib] = useState<{ goal: Goal; withdraw: boolean } | null>(null);
  const { run } = useAction(onDone);

  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Skeleton className="h-40" />;
  return (
    <div>
      {data.overcommitted.map((o) => (
        <Card key={o.wallet_id} className="mb-3 border-warn/50 text-[13px]">
          ⚠️ На «{o.name}» отложено {fmtMoney(o.reserved)}, а осталось {fmtMoney(o.balance)}. Снимите часть резерва с целей.
        </Card>
      ))}
      {data.items.length === 0 ? (
        <Card><Empty icon="🎯" title="Целей пока нет" text="Поставьте цель — посчитаю, сколько откладывать в месяц." action={<Button onClick={() => setEdit("new")}>Создать цель</Button>} /></Card>
      ) : (
        <div className="space-y-3">
          {data.items.map((g) => (
            <Card key={g.id}>
              <div className="mb-2 flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-[16px] font-semibold">🎯 {g.name}</p>
                  <p className="text-[13px] text-muted num">{fmtMoney(g.current, g.currency)} из {fmtMoney(g.target, g.currency)}</p>
                </div>
                <span className={cx("shrink-0 rounded-full px-2 py-0.5 text-[12px] font-semibold", g.status === "achieved" ? "bg-income/15 text-income" : "bg-surface-2 text-muted")}>
                  {g.status === "achieved" ? "Достигнута" : `${g.pct}%`}
                </span>
              </div>
              <Progress pct={g.pct} />
              <p className="mt-2 text-[13px] text-muted">
                {g.status === "achieved"
                  ? "Цель достигнута 🎉"
                  : g.monthly
                    ? `Откладывать ${fmtMoney(g.monthly, g.currency)} в месяц до ${new Date(g.target_date!).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" })}`
                    : g.overdue
                      ? "Срок прошёл — обновите дату или сумму"
                      : `Осталось ${fmtMoney(g.left, g.currency)}`}
              </p>
              {g.wallets.length > 0 && <p className="mt-1 text-[12px] text-muted">Где лежит: {g.wallets.map((w) => `${w.name} ${fmtMoney(w.amount)}`).join(", ")}</p>}
              <div className="mt-3 grid grid-cols-2 gap-2">
                <Button onClick={() => setContrib({ goal: g, withdraw: false })}>Отложить</Button>
                <Button variant="secondary" onClick={() => setContrib({ goal: g, withdraw: true })} disabled={!g.wallets.length}>Снять</Button>
              </div>
              <div className="mt-1 flex justify-between">
                <Button variant="ghost" onClick={() => setEdit(g)}>Изменить</Button>
                <Button variant="ghost" className="text-muted" onClick={async () => {
                  if (await confirmDialog(`Отправить цель «${g.name}» в архив? Отложенные деньги станут свободными.`)) await run(() => api(`/goals/${g.id}/archive`, { method: "POST" }), "Цель в архиве");
                }}>В архив</Button>
              </div>
            </Card>
          ))}
          <Button variant="secondary" className="w-full" onClick={() => setEdit("new")}>+ Новая цель</Button>
        </div>
      )}
      {edit && <GoalForm goal={edit === "new" ? null : edit} onClose={() => setEdit(null)} onDone={onDone} />}
      {contrib && <ContributionForm goal={contrib.goal} withdraw={contrib.withdraw} onClose={() => setContrib(null)} onDone={onDone} />}
    </div>
  );
}

// ---------------------------------------------------------------- бюджеты

function monthKey(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function BudgetForm({ month, item, onClose, onDone }: { month: string; item: BudgetItem | null; onClose: () => void; onDone: (m: string) => void }) {
  const { categories } = useStore();
  const sugg = useLoad<{ items: { category_id: number; name: string; icon: string; months: number; average: string; suggested: string }[]; note: string }>(`/budgets/suggestions?month=${month}`);
  const [categoryId, setCategoryId] = useState<string>(item ? (item.category_id == null ? "total" : String(item.category_id)) : "");
  const [limit, setLimit] = useState(item ? item.limit.replace(/\.00$/, "") : "");
  const { busy, error, run } = useAction(onDone);
  const a = normalizeAmount(limit);
  const s = sugg.data?.items.find((x) => String(x.category_id) === categoryId);
  const save = () =>
    run(() => api("/budgets", { method: "PUT", body: { month, category_id: categoryId === "total" ? null : Number(categoryId), limit: a } }), "Бюджет сохранён", onClose);
  return (
    <Sheet open onClose={onClose} title={item ? "Изменить бюджет" : "Новый бюджет"}>
      <Field label="Категория">
        <select className={inputCls} value={categoryId} disabled={!!item} onChange={(e) => setCategoryId(e.target.value)}>
          <option value="">Выберите</option>
          <option value="total">Весь месяц (все расходы)</option>
          {categories.filter((c) => c.kind === "expense" && !c.is_archived).map((c) => <option key={c.id} value={c.id}>{c.icon} {c.name}</option>)}
        </select>
      </Field>
      <Field label="Лимит на месяц, ₸" hint={s ? `В среднем вы тратите ${fmtMoney(s.average)} (за ${s.months} мес.)` : undefined}>
        <input className={inputCls} inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} />
      </Field>
      {s && !limit && <Button variant="secondary" className="mb-3 w-full" onClick={() => setLimit(s.suggested.replace(/\.00$/, ""))}>Взять {fmtMoney(s.suggested)} по истории</Button>}
      {error && <p className="mb-3 text-sm text-expense" role="alert">{error}</p>}
      <Button className="w-full" disabled={!a || !categoryId || busy} onClick={save}>{busy ? "Сохраняю…" : "Сохранить"}</Button>
      {item && (
        <Button variant="danger" className="mt-2 w-full" disabled={busy} onClick={async () => {
          if (await confirmDialog("Удалить этот бюджет?")) await run(() => api(`/budgets/${item.id}`, { method: "DELETE" }), "Бюджет удалён", onClose);
        }}>Удалить бюджет</Button>
      )}
      {!item && sugg.data && sugg.data.items.length > 0 && (
        <>
          <SectionTitle>Подсказки по вашей истории</SectionTitle>
          <div className="space-y-1">
            {sugg.data.items.slice(0, 6).map((x) => (
              <button key={x.category_id} className="flex min-h-11 w-full items-center justify-between rounded-xl px-2 text-left text-[14px] active:bg-surface-2" onClick={() => { setCategoryId(String(x.category_id)); setLimit(x.suggested.replace(/\.00$/, "")); }}>
                <span>{x.icon} {x.name}</span><span className="num text-muted">~{fmtMoney(x.suggested)}</span>
              </button>
            ))}
          </div>
          <p className="mt-2 text-[12px] text-muted">{sugg.data.note}</p>
        </>
      )}
    </Sheet>
  );
}

function BudgetsPanel({ onDone }: { onDone: (m: string) => void }) {
  const [month, setMonth] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  const key = monthKey(month);
  const { data, error, reload } = useLoad<{ items: BudgetItem[]; total_spent: string; unbudgeted_spent: string }>(`/budgets?month=${key}`, [key]);
  const [edit, setEdit] = useState<BudgetItem | null | "new">(null);
  const { run } = useAction(onDone);
  const prevKey = monthKey(new Date(month.getFullYear(), month.getMonth() - 1, 1));
  const shift = (n: number) => setMonth(new Date(month.getFullYear(), month.getMonth() + n, 1));

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <button className="min-h-11 min-w-11 text-xl text-accent" onClick={() => shift(-1)} aria-label="Предыдущий месяц">‹</button>
        <p className="font-semibold">{MONTHS[month.getMonth()]} {month.getFullYear()}</p>
        <button className="min-h-11 min-w-11 text-xl text-accent" onClick={() => shift(1)} aria-label="Следующий месяц">›</button>
      </div>
      {error && <ErrorBox message={error} onRetry={reload} />}
      {!data ? <Skeleton className="h-40" /> : data.items.length === 0 ? (
        <Card>
          <Empty icon="📋" title="Бюджетов на этот месяц нет" text="Задайте лимиты по категориям — предупрежу на 70%, 90% и 100%."
            action={<div className="flex flex-col gap-2"><Button onClick={() => setEdit("new")}>Добавить бюджет</Button><Button variant="secondary" onClick={() => run(() => api("/budgets/copy", { method: "POST", body: { from_month: prevKey, to_month: key } }), "Скопировано")}>Скопировать с прошлого месяца</Button></div>} />
        </Card>
      ) : (
        <>
          <Card className="space-y-4">
            {data.items.map((b) => (
              <button key={b.id} className="block w-full text-left" onClick={() => setEdit(b)}>
                <div className="mb-1 flex justify-between gap-2 text-[14px]">
                  <span className="truncate">{b.icon} {b.name}</span>
                  <span className="num shrink-0 text-muted">{fmtMoney(b.spent)} / {fmtMoney(b.limit)}</span>
                </div>
                <Progress pct={b.pct} level={b.level} />
                <p className={cx("mt-1 text-[12px]", b.level === "over" ? "text-expense" : "text-muted")}>
                  {b.level === "over" ? `Перерасход ${fmtMoney(b.left.replace("-", ""))}` : `Осталось ${fmtMoney(b.left)} · ${b.pct}%`}
                </p>
              </button>
            ))}
          </Card>
          <p className="mt-2 px-1 text-[12px] text-muted">Всего потрачено {fmtMoney(data.total_spent)}, из них вне бюджетов {fmtMoney(data.unbudgeted_spent)}.</p>
          <Button variant="secondary" className="mt-3 w-full" onClick={() => setEdit("new")}>+ Добавить бюджет</Button>
        </>
      )}
      {edit && <BudgetForm month={key} item={edit === "new" ? null : edit} onClose={() => setEdit(null)} onDone={onDone} />}
    </div>
  );
}

export function Goals({ onDone }: { onDone: (m: string) => void }) {
  const [tab, setTab] = useState<"goals" | "budgets">("goals");
  return (
    <div>
      <Segmented value={tab} onChange={setTab} className="mb-3" options={[{ value: "goals", label: "Цели" }, { value: "budgets", label: "Бюджеты" }]} />
      {tab === "goals" ? <GoalsPanel onDone={onDone} /> : <BudgetsPanel onDone={onDone} />}
    </div>
  );
}
