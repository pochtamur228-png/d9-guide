import { useState } from "react";
import { ImportSheet } from "../components/ImportSheet";
import { Button, Card, cx, Empty, Field, inputCls, SectionTitle, Segmented, Sheet, Toggle, WALLET_ICON, WALLET_TYPE_NAME } from "../components/ui";
import { api, ApiError, type Category, type Settings as S, type Wallet, type WalletType } from "../lib/api";
import { fmtMoney, isNegative, normalizeAmount } from "../lib/money";
import { useLoad, useStore } from "../lib/store";
import { confirmDialog, haptic } from "../lib/telegram";

function useSave(onDone: (m: string) => void) {
  const { bump } = useStore();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run<T>(fn: () => Promise<T>, msg?: string): Promise<T | null> {
    setBusy(true);
    setError(null);
    try {
      const r = await fn();
      haptic("success");
      bump();
      if (msg) onDone(msg);
      return r;
    } catch (e) {
      haptic("error");
      setError(e instanceof ApiError ? e.message : "Не удалось сохранить");
      return null;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, setError, run };
}

// ---------------------------------------------------------------- кошельки

function WalletSheet({ wallet, onClose, onDone }: { wallet: Wallet | null; onClose: () => void; onDone: (m: string) => void }) {
  const [name, setName] = useState(wallet?.name ?? "");
  const [type, setType] = useState<WalletType>(wallet?.type ?? "card");
  const [currency, setCurrency] = useState(wallet?.currency ?? "KZT");
  const [opening, setOpening] = useState(wallet ? wallet.opening_balance.replace(/\.00$/, "") : "");
  const [aliases, setAliases] = useState(wallet?.aliases.join(", ") ?? "");
  const { busy, error, run } = useSave(onDone);
  const openingNorm = opening.trim() === "" || /^-?0+([.,]0+)?$/.test(opening.trim()) ? "0" : normalizeAmount(opening, true);

  const save = async () => {
    const body = { name: name.trim(), type, opening_balance: openingNorm, aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean) };
    const r = wallet
      ? await run(() => api(`/wallets/${wallet.id}`, { method: "PATCH", body }), "Кошелёк сохранён")
      : await run(() => api("/wallets", { method: "POST", body: { ...body, currency } }), "Кошелёк добавлен");
    if (r) onClose();
  };

  return (
    <Sheet open onClose={onClose} title={wallet ? wallet.name : "Новый кошелёк"}>
      {wallet && <ReconcileBlock wallet={wallet} onDone={onDone} />}
      <Field label="Название"><input className={inputCls} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} placeholder="Kaspi Gold" /></Field>
      <Field label="Тип">
        <select className={inputCls} value={type} onChange={(e) => setType(e.target.value as WalletType)}>
          {(Object.keys(WALLET_TYPE_NAME) as WalletType[]).map((t) => <option key={t} value={t}>{WALLET_ICON[t]} {WALLET_TYPE_NAME[t]}</option>)}
        </select>
      </Field>
      {!wallet && (
        <Field label="Валюта" hint="Потом изменить нельзя">
          <select className={inputCls} value={currency} onChange={(e) => setCurrency(e.target.value)}>
            {["KZT", "USD", "EUR", "RUB"].map((c) => <option key={c}>{c}</option>)}
          </select>
        </Field>
      )}
      <Field label="Начальный остаток" hint={wallet ? "Изменение пересчитает текущий остаток. Чтобы поправить расхождение с банком — используйте сверку выше." : "Сколько на кошельке сейчас"}>
        <input className={inputCls} inputMode="decimal" value={opening} onChange={(e) => setOpening(e.target.value)} placeholder="0" />
      </Field>
      <Field label="Как называете в боте" hint="Через запятую: «каспи, голд». Бот узнает кошелёк по этим словам.">
        <input className={inputCls} value={aliases} onChange={(e) => setAliases(e.target.value)} />
      </Field>
      <p className="mb-3 text-[12px] text-muted">🔒 Номера карт, CVV, PIN и пароли здесь не нужны и не хранятся.</p>
      {error && <p className="mb-3 text-sm text-expense" role="alert">{error}</p>}
      <Button className="w-full" disabled={!name.trim() || !openingNorm || busy} onClick={save}>{busy ? "Сохраняю…" : "Сохранить"}</Button>
      {wallet && (
        <Button variant="danger" className="mt-2 w-full" disabled={busy} onClick={async () => {
          if (wallet.is_active) {
            if (!(await confirmDialog(`Отправить «${wallet.name}» в архив? История операций сохранится.`))) return;
            if (await run(() => api(`/wallets/${wallet.id}/archive`, { method: "POST" }), "Кошелёк в архиве")) onClose();
          } else if (await run(() => api(`/wallets/${wallet.id}/unarchive`, { method: "POST" }), "Кошелёк восстановлен")) onClose();
        }}>{wallet.is_active ? "В архив" : "Вернуть из архива"}</Button>
      )}
    </Sheet>
  );
}

function ReconcileBlock({ wallet, onDone }: { wallet: Wallet; onDone: (m: string) => void }) {
  const [actual, setActual] = useState("");
  const [preview, setPreview] = useState<{ calculated: string; actual: string; difference: string } | null>(null);
  const { busy, error, run } = useSave(onDone);
  const history = useLoad<{ id: number; difference: string; created_at: string }[]>(`/wallets/${wallet.id}/reconciliations`);
  const val = actual.trim() === "" ? null : /^-?0+([.,]0+)?$/.test(actual.trim()) ? "0" : normalizeAmount(actual, true);
  if (!wallet.is_active) return null;
  return (
    <Card className="mb-4">
      <p className="mb-1 font-semibold">Сверка с банком</p>
      <p className="mb-3 text-[13px] text-muted">По записям: <span className="num font-semibold text-fg">{fmtMoney(wallet.current_balance, wallet.currency)}</span>. Введите, сколько показывает банк или кошелёк.</p>
      <div className="flex gap-2">
        <input className={inputCls} inputMode="decimal" placeholder="Реальный остаток" value={actual} onChange={(e) => { setActual(e.target.value); setPreview(null); }} />
        <Button variant="secondary" disabled={!val || busy} onClick={async () => {
          const r = await run(() => api<{ calculated: string; actual: string; difference: string }>(`/wallets/${wallet.id}/reconcile`, { method: "POST", body: { actual: val } }));
          if (r) setPreview(r);
        }}>Сверить</Button>
      </div>
      {preview && (
        <div className="mt-3 rounded-xl bg-surface-2 p-3 text-[14px]">
          {preview.difference === "0.00" ? (
            <p>✅ Всё сходится.</p>
          ) : (
            <>
              <p>Расхождение: <b className={cx("num", isNegative(preview.difference) ? "text-expense" : "text-income")}>{fmtMoney(preview.difference, wallet.currency, { signed: true })}</b></p>
              <p className="mt-1 text-[12px] text-muted">История не меняется. Будет создана отдельная корректировка, она не попадёт в доходы и расходы.</p>
            </>
          )}
          <Button className="mt-3 w-full" disabled={busy} onClick={async () => {
            if (await run(() => api(`/wallets/${wallet.id}/reconcile`, { method: "POST", body: { actual: val, confirm: true } }), preview.difference === "0.00" ? "Сверка сохранена" : "Корректировка создана")) {
              setPreview(null);
              setActual("");
              history.reload();
            }
          }}>{preview.difference === "0.00" ? "Отметить сверку" : "Подтвердить корректировку"}</Button>
        </div>
      )}
      {error && <p className="mt-2 text-sm text-expense" role="alert">{error}</p>}
      {history.data && history.data.length > 0 && (
        <p className="mt-3 text-[12px] text-muted">Последняя сверка: {new Date(history.data[0].created_at).toLocaleDateString("ru-RU")} · {history.data[0].difference === "0.00" ? "без расхождений" : fmtMoney(history.data[0].difference, wallet.currency, { signed: true })}</p>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- категории

function CategoriesSheet({ onClose, onDone }: { onClose: () => void; onDone: (m: string) => void }) {
  const { categories } = useStore();
  const [kind, setKind] = useState<"expense" | "income">("expense");
  const [name, setName] = useState("");
  const [icon, setIcon] = useState("");
  const { busy, error, run } = useSave(onDone);
  const list = categories.filter((c) => c.kind === kind);
  return (
    <Sheet open onClose={onClose} title="Категории">
      <Segmented value={kind} onChange={setKind} className="mb-3" options={[{ value: "expense", label: "Расходы" }, { value: "income", label: "Доходы" }]} />
      <div className="mb-4 flex gap-2">
        <input className={cx(inputCls, "w-16 text-center")} maxLength={4} placeholder="🙂" value={icon} onChange={(e) => setIcon(e.target.value)} aria-label="Значок" />
        <input className={inputCls} maxLength={60} placeholder="Новая категория" value={name} onChange={(e) => setName(e.target.value)} />
        <Button disabled={!name.trim() || busy} onClick={async () => {
          if (await run(() => api("/categories", { method: "POST", body: { name: name.trim(), kind, icon: icon.trim() } }), "Категория добавлена")) { setName(""); setIcon(""); }
        }}>+</Button>
      </div>
      {error && <p className="mb-3 text-sm text-expense">{error}</p>}
      <div className="divide-y divide-line">
        {list.map((c: Category) => (
          <div key={c.id} className="flex min-h-12 items-center justify-between gap-2">
            <span className={cx(c.is_archived && "text-muted line-through")}>{c.icon} {c.name}{c.is_system && <span className="ml-1 text-[11px] text-muted">системная</span>}</span>
            <Button variant="ghost" className="text-[13px]" onClick={() => run(() => api(`/categories/${c.id}`, { method: "PATCH", body: { is_archived: !c.is_archived } }), c.is_archived ? "Категория возвращена" : "Категория скрыта")}>
              {c.is_archived ? "Вернуть" : "Скрыть"}
            </Button>
          </div>
        ))}
      </div>
      <p className="mt-3 text-[12px] text-muted">Скрытые категории остаются в старых операциях, но не предлагаются для новых.</p>
    </Sheet>
  );
}

// ---------------------------------------------------------------- перенос из Кошелька

interface LegacyPreview { total_records: number; to_import: number; already_imported: number; by_kind: Record<string, number>; opening_balance: string | null; date_from: string | null; date_to: string | null; errors: string[]; warnings: string[]; goal: { name: string } | null }

function LegacySheet({ onClose, onDone }: { onClose: () => void; onDone: (m: string) => void }) {
  const [text, setText] = useState("");
  const [pv, setPv] = useState<LegacyPreview | null>(null);
  const { busy, error, run } = useSave(onDone);
  return (
    <Sheet open onClose={onClose} title="Перенос из «Кошелька»">
      <ol className="mb-3 list-decimal space-y-1 pl-5 text-[13px] text-muted">
        <li>Откройте старое приложение «Кошелёк».</li>
        <li>Настройки → Резервная копия → скопируйте текст.</li>
        <li>Вставьте его сюда.</li>
      </ol>
      <textarea className={cx(inputCls, "min-h-32 py-2 font-mono text-[12px]")} value={text} onChange={(e) => { setText(e.target.value); setPv(null); }} placeholder='{"v":1,"e":[...]}' />
      {error && <p className="mt-2 text-sm text-expense" role="alert">{error}</p>}
      {!pv ? (
        <Button className="mt-3 w-full" disabled={text.trim().length < 2 || busy} onClick={async () => {
          const r = await run(() => api<{ preview: LegacyPreview }>("/imports/koshelek", { method: "POST", body: { backup: text.trim() } }));
          if (r) setPv(r.preview);
        }}>{busy ? "Проверяю…" : "Проверить"}</Button>
      ) : (
        <div className="mt-3 rounded-xl bg-surface-2 p-3 text-[14px]">
          <p className="font-semibold">Будет перенесено записей: {pv.to_import}</p>
          <p className="text-[13px] text-muted">Доходов {pv.by_kind.income}, расходов {pv.by_kind.expense}, в копилку {pv.by_kind.to_piggy}, из копилки {pv.by_kind.from_piggy}, сверок {pv.by_kind.adjustments}</p>
          {pv.opening_balance && <p className="text-[13px] text-muted">Начальный остаток: {fmtMoney(pv.opening_balance)}</p>}
          {pv.date_from && <p className="text-[13px] text-muted">Период: {new Date(pv.date_from).toLocaleDateString("ru-RU")} — {new Date(pv.date_to!).toLocaleDateString("ru-RU")}</p>}
          {pv.goal && <p className="text-[13px] text-muted">Цель: {pv.goal.name}</p>}
          {pv.warnings.map((w) => <p key={w} className="mt-1 text-[13px] text-warn">⚠️ {w}</p>)}
          {pv.errors.length > 0 && <p className="mt-1 text-[13px] text-muted">Пропущено записей с ошибками: {pv.errors.length}</p>}
          <Button className="mt-3 w-full" disabled={busy || pv.to_import === 0} onClick={async () => {
            const r = await run(() => api<{ result: { created: number } }>("/imports/koshelek", { method: "POST", body: { backup: text.trim(), confirm: true } }));
            if (r) { onDone(`Перенесено: ${r.result.created}`); onClose(); }
          }}>{pv.to_import === 0 ? "Нечего переносить" : "Перенести"}</Button>
        </div>
      )}
    </Sheet>
  );
}

// ---------------------------------------------------------------- экран

export function Settings({ onDone }: { onDone: (m: string) => void }) {
  const { settings, wallets, setSettings } = useStore();
  const [sheet, setSheet] = useState<null | "categories" | "legacy" | "import" | { wallet: Wallet | null }>(null);
  const banks = useLoad<{ code: string; name: string; availability: string; note: string }[]>("/banking/providers");
  const [showArchived, setShowArchived] = useState(false);
  const [threshold, setThreshold] = useState<string | null>(null);
  const { error, run } = useSave(onDone);

  const patch = async (body: Partial<Record<keyof S, unknown>>) => {
    const r = await run(() => api<S>("/settings", { method: "PATCH", body }));
    if (r) setSettings(r);
  };
  if (!settings) return null;
  const list = wallets.filter((w) => showArchived || w.is_active);

  return (
    <div>
      <SectionTitle>Оформление</SectionTitle>
      <Segmented value={settings.theme} onChange={(t) => { setSettings({ ...settings, theme: t }); void patch({ theme: t }); }}
        options={[{ value: "system", label: "Как в Telegram" }, { value: "dark", label: "Тёмная" }, { value: "light", label: "Светлая" }]} />

      <SectionTitle action={<button className="-my-2 min-h-11 min-w-11 px-2 text-[13px] text-accent" onClick={() => setSheet({ wallet: null })}>+ Добавить</button>}>Кошельки</SectionTitle>
      <Card className="py-1">
        {list.length === 0 ? <Empty icon="👛" title="Кошельков нет" text="Добавьте карту, наличные и сбережения." /> : list.map((w) => (
          <button key={w.id} className="flex min-h-14 w-full items-center gap-3 px-1 py-2 text-left" onClick={() => setSheet({ wallet: w })}>
            <span className="text-xl" aria-hidden>{WALLET_ICON[w.type]}</span>
            <span className="min-w-0 flex-1">
              <span className={cx("block truncate font-medium", !w.is_active && "text-muted")}>{w.name}{!w.is_active && " · архив"}</span>
              <span className="block text-[12px] text-muted">{WALLET_TYPE_NAME[w.type]} · {w.currency}</span>
            </span>
            <span className="num font-semibold">{fmtMoney(w.current_balance, w.currency)}</span>
          </button>
        ))}
      </Card>
      {wallets.some((w) => !w.is_active) && <Toggle checked={showArchived} onChange={setShowArchived} label="Показывать архивные" />}

      <SectionTitle>Категории</SectionTitle>
      <Card onClick={() => setSheet("categories")}><p className="flex justify-between"><span>Свои категории и скрытие</span><span className="text-muted">›</span></p></Card>

      <SectionTitle>Уведомления в боте</SectionTitle>
      <Card className="divide-y divide-line py-1">
        <Toggle checked={settings.notify_large_expense} onChange={(v) => patch({ notify_large_expense: v })} label="Крупная трата" hint={`От ${fmtMoney(settings.large_expense_threshold)}`} />
        <Toggle checked={settings.notify_budget} onChange={(v) => patch({ notify_budget: v })} label="Бюджеты" hint="70%, 90% и 100% лимита" />
        <Toggle checked={settings.notify_daily} onChange={(v) => patch({ notify_daily: v })} label="Итоги дня" hint={`В ${settings.daily_summary_time.slice(0, 5)}`} />
        <Toggle checked={settings.notify_weekly} onChange={(v) => patch({ notify_weekly: v })} label="Итоги недели" hint="По понедельникам" />
        <Toggle checked={settings.notify_monthly} onChange={(v) => patch({ notify_monthly: v })} label="Итоги месяца" hint="1-го числа" />
        <Toggle checked={settings.notify_goals} onChange={(v) => patch({ notify_goals: v })} label="Напоминания о целях" hint="1-го числа" />
        <div className="flex gap-2 py-3">
          <Field label="Порог крупной траты, ₸">
            <input className={inputCls} inputMode="decimal" value={threshold ?? settings.large_expense_threshold.replace(/\.00$/, "")} onChange={(e) => setThreshold(e.target.value)}
              onBlur={() => { const v = threshold && normalizeAmount(threshold); if (v) void patch({ large_expense_threshold: v }); setThreshold(null); }} />
          </Field>
          <Field label="Итоги дня в">
            <input type="time" className={inputCls} value={settings.daily_summary_time.slice(0, 5)} onChange={(e) => e.target.value && patch({ daily_summary_time: `${e.target.value}:00` })} />
          </Field>
        </div>
      </Card>
      {error && <p className="mt-2 text-sm text-expense" role="alert">{error}</p>}

      <SectionTitle>Данные</SectionTitle>
      <Card className="divide-y divide-line py-1">
        <button className="flex min-h-12 w-full items-center justify-between text-left" onClick={() => setSheet("import")} disabled={!wallets.some((w) => w.is_active)}>
          <span>Импорт выписки (CSV, Excel)</span><span className="text-muted">›</span>
        </button>
        <button className="flex min-h-12 w-full items-center justify-between text-left" onClick={() => setSheet("legacy")}>
          <span>Перенести из «Кошелька»</span><span className="text-muted">›</span>
        </button>
      </Card>

      <SectionTitle>Подключение банков</SectionTitle>
      <Card className="text-[13px]">
        {banks.data?.map((b) => (
          <p key={b.code} className="flex justify-between gap-2 py-1"><span>{b.name}</span><span className="text-muted">{b.availability === "available" ? "доступно" : "нет официального доступа"}</span></p>
        ))}
        <p className="mt-2 text-[12px] text-muted">Автоматической синхронизации пока нет: банки не дают сторонним приложениям официальный доступ к личным операциям. Мы не просим пароли, коды из SMS и данные карт. Пока — импорт выписки.</p>
      </Card>

      <SectionTitle>О приложении</SectionTitle>
      <Card className="text-[13px] text-muted">
        <p>FINTRACK · личное приложение. Доступ только с вашего Telegram-аккаунта, каждое действие проверяется на сервере.</p>
        <p className="mt-1">Часовой пояс: {settings.timezone} · валюта: {settings.base_currency}</p>
      </Card>

      {sheet === "categories" && <CategoriesSheet onClose={() => setSheet(null)} onDone={onDone} />}
      {sheet === "legacy" && <LegacySheet onClose={() => setSheet(null)} onDone={onDone} />}
      {sheet === "import" && <ImportSheet onClose={() => setSheet(null)} onDone={onDone} />}
      {sheet && typeof sheet === "object" && <WalletSheet wallet={sheet.wallet} onClose={() => setSheet(null)} onDone={onDone} />}
    </div>
  );
}
