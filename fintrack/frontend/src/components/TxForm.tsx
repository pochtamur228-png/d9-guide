import { useMemo, useState } from "react";
import { api, ApiError, newIdempotencyKey, type Tx } from "../lib/api";
import { fmtMoney, normalizeAmount } from "../lib/money";
import { useStore } from "../lib/store";
import { confirmDialog, haptic } from "../lib/telegram";
import { Button, Field, inputCls, Segmented, Sheet, cx } from "./ui";

type FormKind = "expense" | "income" | "transfer";

function toLocalInput(iso?: string): string {
  const d = iso ? new Date(iso) : new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function TxForm({ open, onClose, tx, onSaved }: { open: boolean; onClose: () => void; tx?: Tx | null; onSaved: (msg: string) => void }) {
  if (!open) return null;
  return <TxFormInner onClose={onClose} tx={tx ?? null} onSaved={onSaved} />;
}

function TxFormInner({ onClose, tx, onSaved }: { onClose: () => void; tx: Tx | null; onSaved: (msg: string) => void }) {
  const { activeWallets, wallets, categories, bump } = useStore();
  const isAdjustment = tx?.kind === "adjustment";
  const [kind, setKind] = useState<FormKind>(tx && tx.kind !== "adjustment" ? tx.kind : "expense");
  const [amount, setAmount] = useState(tx ? tx.amount.replace(/\.00$/, "").replace("-", "") : "");
  const [walletId, setWalletId] = useState<number | "">(tx?.wallet_id ?? activeWallets[0]?.id ?? "");
  const [toWalletId, setToWalletId] = useState<number | "">(tx?.to_wallet_id ?? "");
  const [toAmount, setToAmount] = useState(tx?.to_amount?.replace(/\.00$/, "") ?? "");
  const [categoryId, setCategoryId] = useState<number | null>(tx?.category_id ?? null);
  const [when, setWhen] = useState(toLocalInput(tx?.occurred_at));
  const [description, setDescription] = useState(tx?.description ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [idemKey] = useState(newIdempotencyKey);

  // для правки старой операции показываем и архивный кошелёк, если он в ней
  const walletOptions = useMemo(() => {
    const ids = new Set(activeWallets.map((w) => w.id));
    const extra = wallets.filter((w) => !ids.has(w.id) && (w.id === tx?.wallet_id || w.id === tx?.to_wallet_id));
    return [...activeWallets, ...extra];
  }, [activeWallets, wallets, tx]);
  const cats = categories.filter((c) => c.kind === kind && (!c.is_archived || c.id === tx?.category_id));
  const src = walletOptions.find((w) => w.id === walletId);
  const dst = walletOptions.find((w) => w.id === toWalletId);
  const crossCurrency = kind === "transfer" && src && dst && src.currency !== dst.currency;

  const validAmount = normalizeAmount(amount);
  const canSave =
    !busy &&
    validAmount &&
    walletId !== "" &&
    (kind === "transfer" ? toWalletId !== "" && toWalletId !== walletId && (!crossCurrency || normalizeAmount(toAmount)) : categoryId != null);

  async function save() {
    if (!canSave) return;
    setBusy(true);
    setError(null);
    const body = {
      kind,
      amount: validAmount,
      wallet_id: walletId,
      to_wallet_id: kind === "transfer" ? toWalletId : null,
      to_amount: crossCurrency ? normalizeAmount(toAmount) : null,
      category_id: kind === "transfer" ? null : categoryId,
      occurred_at: new Date(when).toISOString(),
      description: description.trim(),
    };
    try {
      if (tx) await api(`/transactions/${tx.id}`, { method: "PUT", body: { ...body, version: tx.version } });
      else await api("/transactions", { method: "POST", body, idempotencyKey: idemKey });
      haptic("success");
      bump();
      onSaved(tx ? "Изменения сохранены" : "Записано");
      onClose();
    } catch (e) {
      haptic("error");
      setError(e instanceof ApiError ? e.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!tx) return;
    const ok = await confirmDialog("Отменить операцию? Остатки пересчитаются, а запись останется в истории с пометкой «отменена».");
    if (!ok) return;
    setBusy(true);
    try {
      await api(`/transactions/${tx.id}?version=${tx.version}`, { method: "DELETE" });
      haptic("success");
      bump();
      onSaved("Операция отменена");
      onClose();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Не удалось отменить");
    } finally {
      setBusy(false);
    }
  }

  if (isAdjustment && tx) {
    return (
      <Sheet open onClose={onClose} title="Корректировка">
        <p className="mb-2 text-sm text-muted">Создана при сверке остатка. Сумму корректировки не меняют: если сверка была ошибочной, отмените её и сверьте заново.</p>
        <p className="mb-4 text-2xl font-bold num">{fmtMoney(tx.amount, tx.currency, { signed: true })}</p>
        {error && <p className="mb-3 text-sm text-expense">{error}</p>}
        <Button variant="danger" className="w-full" onClick={remove} disabled={busy}>
          Отменить корректировку
        </Button>
      </Sheet>
    );
  }

  if (!walletOptions.length) {
    return (
      <Sheet open onClose={onClose} title="Новая операция">
        <p className="mb-4 text-sm text-muted">Сначала добавьте кошелёк: Настройки → Кошельки.</p>
        <Button className="w-full" onClick={onClose}>
          Понятно
        </Button>
      </Sheet>
    );
  }

  return (
    <Sheet open onClose={onClose} title={tx ? "Изменить операцию" : "Новая операция"}>
      <Segmented<FormKind>
        className="mb-4"
        value={kind}
        onChange={(k) => {
          setKind(k);
          setCategoryId(null);
        }}
        options={[
          { value: "expense", label: "Расход" },
          { value: "income", label: "Доход" },
          { value: "transfer", label: "Перевод" },
        ]}
      />
      <Field label="Сумма">
        <div className="relative">
          <input
            className={cx(inputCls, "pr-10 text-2xl font-bold num")}
            inputMode="decimal"
            autoFocus={!tx}
            placeholder="0"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            aria-invalid={amount !== "" && !validAmount}
          />
          <span className="absolute right-3 top-1/2 -translate-y-1/2 text-muted">{src?.currency === "KZT" || !src ? "₸" : src.currency}</span>
        </div>
        {amount !== "" && !validAmount && <span className="mt-1 block text-[12px] text-expense">Введите сумму больше нуля, до двух знаков после запятой</span>}
      </Field>

      <Field label={kind === "income" ? "Куда" : "Откуда"}>
        <select className={inputCls} value={walletId} onChange={(e) => setWalletId(Number(e.target.value))}>
          {walletOptions.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name} · {fmtMoney(w.current_balance, w.currency)}
            </option>
          ))}
        </select>
      </Field>

      {kind === "transfer" ? (
        <>
          <Field label="Куда">
            <select className={inputCls} value={toWalletId} onChange={(e) => setToWalletId(e.target.value ? Number(e.target.value) : "")}>
              <option value="">Выберите кошелёк</option>
              {walletOptions
                .filter((w) => w.id !== walletId)
                .map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
            </select>
          </Field>
          {crossCurrency && (
            <Field label={`Сколько поступило, ${dst?.currency}`} hint="Разные валюты: курс не придумываем, укажите фактическую сумму">
              <input className={inputCls} inputMode="decimal" value={toAmount} onChange={(e) => setToAmount(e.target.value)} />
            </Field>
          )}
          <p className="mb-3 text-[12px] text-muted">Перевод между своими кошельками не считается ни доходом, ни расходом.</p>
        </>
      ) : (
        <div className="mb-3">
          <span className="mb-1 block text-[13px] font-medium text-muted">Категория</span>
          <div className="grid grid-cols-3 gap-2">
            {cats.map((c) => (
              <button
                key={c.id}
                className={cx(
                  "min-h-14 rounded-xl border px-1 py-2 text-[12px] leading-tight transition",
                  categoryId === c.id ? "border-accent bg-accent/15 text-fg" : "border-line bg-surface text-muted",
                )}
                onClick={() => {
                  haptic("tap");
                  setCategoryId(c.id);
                }}
                aria-pressed={categoryId === c.id}
              >
                <span className="block text-lg">{c.icon}</span>
                {c.name}
              </button>
            ))}
          </div>
        </div>
      )}

      <Field label="Дата и время">
        <input type="datetime-local" className={inputCls} value={when} onChange={(e) => setWhen(e.target.value)} />
      </Field>
      <Field label="Описание">
        <input className={inputCls} maxLength={500} placeholder="Необязательно" value={description} onChange={(e) => setDescription(e.target.value)} />
      </Field>

      {error && (
        <p className="mb-3 text-sm text-expense" role="alert">
          {error}
        </p>
      )}
      <Button className="w-full" onClick={save} disabled={!canSave}>
        {busy ? "Сохраняю…" : tx ? "Сохранить изменения" : "Сохранить"}
      </Button>
      {tx && (
        <Button variant="danger" className="mt-2 w-full" onClick={remove} disabled={busy}>
          Отменить операцию
        </Button>
      )}
    </Sheet>
  );
}
