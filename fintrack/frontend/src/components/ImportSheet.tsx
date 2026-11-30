import { useState } from "react";
import { api, apiUpload, ApiError, type ImportBatch, type ImportMapping, type ImportRow } from "../lib/api";
import { fmtMoney } from "../lib/money";
import { useLoad, useStore } from "../lib/store";
import { confirmDialog, haptic } from "../lib/telegram";
import { fmtTime } from "../lib/time";
import { Button, Card, cx, Field, inputCls, SectionTitle, Sheet, Toggle } from "./ui";

const FMT_LABEL: Record<string, string> = {
  "%d.%m.%Y %H:%M:%S": "31.12.2026 23:59:59", "%d.%m.%Y %H:%M": "31.12.2026 23:59", "%d.%m.%Y": "31.12.2026",
  "%d.%m.%y %H:%M": "31.12.26 23:59", "%d.%m.%y": "31.12.26", "%Y-%m-%d %H:%M:%S": "2026-12-31 23:59:59",
  "%Y-%m-%dT%H:%M:%S": "2026-12-31T23:59:59", "%Y-%m-%d %H:%M": "2026-12-31 23:59", "%Y-%m-%d": "2026-12-31",
  "%d/%m/%Y %H:%M:%S": "31/12/2026 23:59:59", "%d/%m/%Y %H:%M": "31/12/2026 23:59", "%d/%m/%Y": "31/12/2026", "%d-%m-%Y": "31-12-2026",
};

function ColSelect({ label, value, headers, onChange, optional }: { label: string; value: number | null; headers: string[]; onChange: (v: number | null) => void; optional?: boolean }) {
  return (
    <Field label={label}>
      <select className={inputCls} value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}>
        <option value="">{optional ? "— нет —" : "Выберите колонку"}</option>
        {headers.map((h, i) => <option key={i} value={i}>{h}</option>)}
      </select>
    </Field>
  );
}

function MappingForm({ batch, onApply, busy }: { batch: ImportBatch; onApply: (m: ImportMapping) => void; busy: boolean }) {
  const [m, setM] = useState<ImportMapping>(batch.mapping!);
  const failed = batch.error_rows >= batch.total_rows;
  const [open, setOpen] = useState(failed);
  const h = batch.headers!;
  const set = (patch: Partial<ImportMapping>) => setM((x) => ({ ...x, ...patch }));
  const cols = (i: number | null) => (i == null ? "—" : h[i]);
  if (!open) {
    return (
      <Card className="mb-3 text-[13px]">
        <div className="flex items-start justify-between gap-2">
          <p className="text-muted">
            Колонки: дата — «{cols(m.date_col)}», {m.mode === "signed" ? `сумма — «${cols(m.amount_col)}»` : `поступления — «${cols(m.income_col)}», списания — «${cols(m.expense_col)}»`}
            {m.description_cols.length ? `, описание — ${m.description_cols.map((c) => `«${h[c]}»`).join(", ")}` : ""}
          </p>
          <button className="-my-2 min-h-10 shrink-0 px-2 text-accent" onClick={() => setOpen(true)}>Изменить</button>
        </div>
      </Card>
    );
  }
  return (
    <Card className="mb-3">
      <p className="mb-3 font-semibold">{failed ? "Укажите колонки выписки" : "Колонки выписки"}</p>
      <ColSelect label="Дата" value={m.date_col} headers={h} onChange={(v) => set({ date_col: v, date_format: null })} />
      <Field label="Формат даты">
        <select className={inputCls} value={m.date_format ?? ""} onChange={(e) => set({ date_format: e.target.value || null })}>
          <option value="">Определить автоматически</option>
          {(batch.date_formats ?? []).map((f) => <option key={f} value={f}>{FMT_LABEL[f] ?? f}</option>)}
        </select>
      </Field>
      <Field label="Суммы в выписке">
        <select className={inputCls} value={m.mode} onChange={(e) => set({ mode: e.target.value as "signed" | "split" })}>
          <option value="signed">Одна колонка (расход с минусом)</option>
          <option value="split">Две колонки: поступления и списания</option>
        </select>
      </Field>
      {m.mode === "signed" ? (
        <>
          <ColSelect label="Сумма" value={m.amount_col} headers={h} onChange={(v) => set({ amount_col: v })} />
          <Toggle checked={m.invert} onChange={(v) => set({ invert: v })} label="Расходы в выписке без минуса" hint="Включите, если списания записаны положительными числами" />
        </>
      ) : (
        <>
          <ColSelect label="Поступления" value={m.income_col} headers={h} onChange={(v) => set({ income_col: v })} />
          <ColSelect label="Списания" value={m.expense_col} headers={h} onChange={(v) => set({ expense_col: v })} />
        </>
      )}
      <p className="mb-1 mt-2 text-[13px] font-medium text-muted">Описание (можно несколько)</p>
      <div className="mb-3 flex flex-wrap gap-2">
        {h.map((name, i) => {
          const on = m.description_cols.includes(i);
          return (
            <button key={i} className={cx("min-h-10 rounded-full border px-3 text-[13px]", on ? "border-accent bg-accent/15" : "border-line text-muted")} aria-pressed={on}
              onClick={() => set({ description_cols: on ? m.description_cols.filter((c) => c !== i) : [...m.description_cols, i].slice(0, 5) })}>
              {name}
            </button>
          );
        })}
      </div>
      <Button variant="secondary" className="w-full" disabled={busy} onClick={() => { onApply(m); setOpen(false); }}>Применить</Button>
    </Card>
  );
}

function RowItem({ row, currency, onChange, walletOptions }: { row: ImportRow; currency: string; onChange: (patch: Record<string, unknown>) => void; walletOptions: { id: number; name: string }[] }) {
  const { categories, settings } = useStore();
  const tz = settings?.timezone ?? "Asia/Almaty";
  const on = row.decision === "import";
  const neg = row.amount?.startsWith("-");
  return (
    <div className={cx("border-b border-line py-2 last:border-0", !on && "opacity-60")}>
      <div className="flex items-start gap-3">
        <label className="-m-2 flex h-11 w-11 shrink-0 cursor-pointer items-center justify-center">
          <input type="checkbox" className="h-6 w-6 accent-[var(--c-accent)]" checked={on} disabled={!!row.error}
            aria-label={`Импортировать строку ${row.row_no}`} onChange={(e) => onChange({ decision: e.target.checked ? "import" : "skip" })} />
        </label>
        <div className="min-w-0 flex-1">
          <div className="flex justify-between gap-2">
            <span className="truncate text-[14px]">{row.description || "Без описания"}</span>
            {row.amount && <span className={cx("num shrink-0 text-[14px] font-semibold", neg ? "" : "text-income")}>{fmtMoney(row.amount, currency, { signed: !neg })}</span>}
          </div>
          <p className="text-[12px] text-muted">
            Строка {row.row_no}
            {row.occurred_at && ` · ${new Date(row.occurred_at).toLocaleDateString("ru-RU", { timeZone: tz })} ${fmtTime(row.occurred_at, tz)}`}
          </p>
          {row.error && <p className="text-[12px] text-expense">⚠️ {row.error}: {row.cells.filter(Boolean).join(" · ").slice(0, 80)}</p>}
          {row.duplicate_reason && <p className="text-[12px] text-warn">⧉ {row.duplicate_reason}</p>}
          {!row.error && on && (
            <div className="mt-1 flex gap-2">
              <select className={cx(inputCls, "min-h-10 flex-1 py-1 text-[13px]")} aria-label="Вид"
                value={row.kind === "transfer" ? `t${row.to_wallet_id}` : "own"}
                onChange={(e) => onChange(e.target.value === "own" ? { kind: neg ? "expense" : "income" } : { kind: "transfer", to_wallet_id: Number(e.target.value.slice(1)) })}>
                <option value="own">{neg ? "Расход" : "Доход"}</option>
                {walletOptions.map((w) => <option key={w.id} value={`t${w.id}`}>Перевод {neg ? "на" : "с"} «{w.name}»</option>)}
              </select>
              {row.kind !== "transfer" && (
                <select className={cx(inputCls, "min-h-10 flex-1 py-1 text-[13px]")} aria-label="Категория" value={row.category_id ?? ""}
                  onChange={(e) => onChange({ category_id: Number(e.target.value) })}>
                  {row.category_id == null && <option value="">Прочие (не распознано)</option>}
                  {categories.filter((c) => c.kind === row.kind && !c.is_archived).map((c) => <option key={c.id} value={c.id}>{c.icon} {c.name}{row.category_auto && row.category_id === c.id ? " · авто" : ""}</option>)}
                </select>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function ImportSheet({ onClose, onDone }: { onClose: () => void; onDone: (m: string) => void }) {
  const { activeWallets, bump } = useStore();
  const [walletId, setWalletId] = useState<number | "">(activeWallets[0]?.id ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [batch, setBatch] = useState<ImportBatch | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "import" | "skip">("all");
  const history = useLoad<ImportBatch[]>(batch ? null : "/imports");

  async function act<T>(fn: () => Promise<T>): Promise<T | null> {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      haptic("error");
      setError(e instanceof ApiError ? e.message : "Ошибка");
      return null;
    } finally {
      setBusy(false);
    }
  }

  const upload = async () => {
    if (!file || walletId === "") return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("wallet_id", String(walletId));
    const b = await act(() => apiUpload<ImportBatch>("/imports", fd));
    if (b) setBatch(b);
  };
  const patchRow = async (row: ImportRow, patch: Record<string, unknown>) => {
    const before = batch;
    // оптимистично: галочка/выбор меняются сразу, сервер подтверждает (или откатываем)
    if (batch) setBatch({ ...batch, rows: batch.rows?.map((r) => (r.id === row.id ? ({ ...r, ...patch } as ImportRow) : r)) });
    const b = await act(() => api<ImportBatch>(`/imports/${batch!.id}/rows`, { method: "PATCH", body: { rows: [{ id: row.id, ...patch }] } }));
    setBatch(b ?? before);
  };
  const commit = async () => {
    if (!(await confirmDialog(`Записать ${batch!.to_import} операций в «${batch!.wallet}»?`))) return;
    const r = await act(() => api<ImportBatch>(`/imports/${batch!.id}/commit`, { method: "POST" }));
    if (r) {
      haptic("success");
      bump();
      onDone(`Импортировано операций: ${r.imported_rows}`);
      onClose();
    }
  };
  const cancel = async () => {
    if (batch) await act(() => api(`/imports/${batch.id}/cancel`, { method: "POST" }));
    onClose();
  };

  const rows = (batch?.rows ?? []).filter((r) => filter === "all" || r.decision === filter);
  const others = activeWallets.filter((w) => w.id !== batch?.wallet_id).map((w) => ({ id: w.id, name: w.name }));

  return (
    <Sheet open onClose={onClose} title="Импорт выписки">
      {!batch ? (
        <>
          <p className="mb-3 text-[13px] text-muted">Загрузите выписку из интернет-банка в формате CSV или Excel (.xlsx). Перед записью покажу каждую строку, найду дубли и уже импортированное. PDF пока не поддерживается.</p>
          <Field label="Кошелёк, к которому относится выписка">
            <select className={inputCls} value={walletId} onChange={(e) => setWalletId(Number(e.target.value))}>
              {activeWallets.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </Field>
          <Field label="Файл">
            <input type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className={cx(inputCls, "py-2")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </Field>
          {error && <p className="mb-3 text-sm text-expense" role="alert">{error}</p>}
          <Button className="w-full" disabled={!file || walletId === "" || busy} onClick={upload}>{busy ? "Читаю файл…" : "Загрузить и проверить"}</Button>
          {history.data && history.data.length > 0 && (
            <>
              <SectionTitle>История импорта</SectionTitle>
              <Card className="divide-y divide-line py-1 text-[13px]">
                {history.data.map((h) => (
                  <div key={h.id} className="flex justify-between gap-2 py-2">
                    <span className="min-w-0 truncate">{h.filename} · {h.wallet}</span>
                    <span className="shrink-0 text-muted">{h.status === "committed" ? `+${h.imported_rows}` : h.status === "cancelled" ? "отменён" : "не завершён"} · {new Date(h.created_at).toLocaleDateString("ru-RU")}</span>
                  </div>
                ))}
              </Card>
            </>
          )}
        </>
      ) : (
        <>
          <Card className="mb-3 text-[14px]">
            <p className="font-semibold">{batch.filename} → {batch.wallet}</p>
            <p className="text-muted">Строк: {batch.total_rows} · к импорту <b className="text-fg">{batch.to_import}</b> · пропуск {batch.to_skip}</p>
            {batch.duplicate_rows > 0 && <p className="text-warn">Похоже на дубли: {batch.duplicate_rows} (по умолчанию пропускаются)</p>}
            {batch.error_rows > 0 && <p className="text-muted">Не распознано строк: {batch.error_rows} (итоги, заголовки и т. п.)</p>}
            {batch.same_file_imported_before && <p className="mt-1 text-warn">⚠️ Этот же файл уже импортировался раньше.</p>}
          </Card>
          <MappingForm batch={batch} busy={busy} onApply={async (m) => { const b = await act(() => api<ImportBatch>(`/imports/${batch.id}/mapping`, { method: "PUT", body: m })); if (b) setBatch(b); }} />
          {error && <p className="mb-3 text-sm text-expense" role="alert">{error}</p>}
          <div className="mb-2 flex gap-2 text-[13px]">
            {(["all", "import", "skip"] as const).map((f) => (
              <button key={f} className={cx("min-h-10 rounded-full border px-3", filter === f ? "border-accent text-accent" : "border-line text-muted")} onClick={() => setFilter(f)}>
                {f === "all" ? "Все" : f === "import" ? "К импорту" : "Пропуск"}
              </button>
            ))}
          </div>
          <Card className="mb-3 py-1">
            {rows.length === 0 ? <p className="py-4 text-center text-sm text-muted">Нет строк</p> : rows.map((r) => (
              <RowItem key={r.id} row={r} currency={batch.currency} walletOptions={others} onChange={(p) => patchRow(r, p)} />
            ))}
          </Card>
          <Button className="w-full" disabled={busy || batch.to_import === 0} onClick={commit}>
            {busy ? "Подождите…" : batch.to_import === 0 ? "Нечего импортировать" : `Импортировать ${batch.to_import}`}
          </Button>
          <Button variant="danger" className="mt-2 w-full" disabled={busy} onClick={cancel}>Отменить импорт</Button>
        </>
      )}
    </Sheet>
  );
}
