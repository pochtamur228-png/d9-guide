import { useEffect, useState } from "react";
import { Card, Empty, ErrorBox, inputCls, Spinner, Toggle, cx } from "../components/ui";
import { TxRow } from "../components/TxRow";
import { dayHeader } from "../lib/time";
import { api, ApiError, type Tx } from "../lib/api";
import { useStore } from "../lib/store";

interface Page {
  items: Tx[];
  next_before_id: number | null;
}

export function Transactions({ onOpenTx }: { onOpenTx: (tx: Tx) => void }) {
  const { version, activeWallets, categories, settings } = useStore();
  const tz = settings?.timezone ?? "Asia/Almaty";
  const [kind, setKind] = useState("");
  const [walletId, setWalletId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [q, setQ] = useState("");
  const [qDebounced, setQDebounced] = useState("");
  const [showVoided, setShowVoided] = useState(false);
  const [items, setItems] = useState<Tx[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => setQDebounced(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  const query = (before?: number) => {
    const p = new URLSearchParams({ limit: "50" });
    if (kind) p.set("kind", kind);
    if (walletId) p.set("wallet_id", walletId);
    if (categoryId) p.set("category_id", categoryId);
    if (qDebounced) p.set("q", qDebounced);
    if (showVoided) p.set("include_voided", "true");
    if (before) p.set("before_id", String(before));
    return `/transactions?${p}`;
  };

  useEffect(() => {
    let alive = true;
    setLoading(true);
    api<Page>(query())
      .then((r) => {
        if (!alive) return;
        setItems(r.items);
        setNext(r.next_before_id);
        setError(null);
      })
      .catch((e) => alive && setError(e instanceof ApiError ? e.message : "Ошибка загрузки"))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, walletId, categoryId, qDebounced, showVoided, version]);

  async function more() {
    if (!next) return;
    try {
      const r = await api<Page>(query(next));
      setItems((x) => [...x, ...r.items]);
      setNext(r.next_before_id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Ошибка загрузки");
    }
  }

  const groups: { day: string; items: Tx[] }[] = [];
  for (const t of items) {
    const day = dayHeader(t.occurred_at, tz);
    if (!groups.length || groups[groups.length - 1].day !== day) groups.push({ day, items: [] });
    groups[groups.length - 1].items.push(t);
  }
  const activeFilters = [kind, walletId, categoryId].filter(Boolean).length + (showVoided ? 1 : 0);

  return (
    <div>
      <div className="mb-3 flex gap-2">
        <input className={inputCls} type="search" placeholder="Поиск по описанию" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Поиск" />
        <button
          className={cx("min-h-11 shrink-0 rounded-xl border px-3 text-[14px]", activeFilters ? "border-accent text-accent" : "border-line text-muted")}
          onClick={() => setFiltersOpen((v) => !v)}
          aria-expanded={filtersOpen}
        >
          Фильтры{activeFilters ? ` · ${activeFilters}` : ""}
        </button>
      </div>
      {filtersOpen && (
        <Card className="mb-3 space-y-2">
          <select className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Вид">
            <option value="">Все виды</option>
            <option value="expense">Расходы</option>
            <option value="income">Доходы</option>
            <option value="transfer">Переводы</option>
            <option value="adjustment">Корректировки</option>
          </select>
          <select className={inputCls} value={walletId} onChange={(e) => setWalletId(e.target.value)} aria-label="Кошелёк">
            <option value="">Все кошельки</option>
            {activeWallets.map((w) => (
              <option key={w.id} value={w.id}>{w.name}</option>
            ))}
          </select>
          <select className={inputCls} value={categoryId} onChange={(e) => setCategoryId(e.target.value)} aria-label="Категория">
            <option value="">Все категории</option>
            {categories.filter((c) => !c.is_archived).map((c) => (
              <option key={c.id} value={c.id}>{c.icon} {c.name}</option>
            ))}
          </select>
          <Toggle checked={showVoided} onChange={setShowVoided} label="Показывать отменённые" />
        </Card>
      )}
      {error && <ErrorBox message={error} />}
      {loading && !items.length ? (
        <Spinner />
      ) : !items.length ? (
        <Card>
          <Empty icon="🔍" title={activeFilters || qDebounced ? "Ничего не найдено" : "Операций пока нет"} text={activeFilters || qDebounced ? "Измените фильтры или поиск." : "Нажмите «+», чтобы добавить первую."} />
        </Card>
      ) : (
        groups.map((g) => (
          <div key={g.day} className="mb-3">
            <p className="mb-1 px-1 text-[13px] font-semibold text-muted">{g.day}</p>
            <Card className="py-1">
              {g.items.map((t) => (
                <TxRow key={t.id} tx={t} onClick={() => onOpenTx(t)} />
              ))}
            </Card>
          </div>
        ))
      )}
      {next && (
        <button className="min-h-11 w-full text-accent" onClick={more}>
          Показать ещё
        </button>
      )}
    </div>
  );
}
