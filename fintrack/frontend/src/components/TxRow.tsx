import type { Tx } from "../lib/api";
import { fmtMoney } from "../lib/money";
import { useStore } from "../lib/store";
import { fmtTime } from "../lib/time";
import { cx } from "./ui";

const SOURCE_LABEL: Record<string, string> = { bot: "бот", import: "импорт", legacy: "Кошелёк", banking: "банк" };

export function TxRow({ tx, onClick }: { tx: Tx; onClick?: () => void }) {
  const { walletName, category, settings } = useStore();
  const cat = category(tx.category_id);
  const voided = tx.status === "voided";
  let icon = cat?.icon ?? "•";
  let title = cat?.name ?? "";
  let sub = walletName(tx.wallet_id);
  let amount = fmtMoney(tx.amount, tx.currency);
  let tone = "";
  if (tx.kind === "transfer") {
    icon = "🔁";
    title = "Перевод";
    sub = `${walletName(tx.wallet_id)} → ${walletName(tx.to_wallet_id)}`;
    tone = "text-transfer";
  } else if (tx.kind === "adjustment") {
    icon = "⚖️";
    title = "Корректировка";
    amount = fmtMoney(tx.amount, tx.currency, { signed: true });
    tone = "text-muted";
  } else if (tx.kind === "income") {
    amount = "+" + amount;
    tone = "text-income";
  } else {
    amount = "−" + amount;
  }
  const time = fmtTime(tx.occurred_at, settings?.timezone ?? "Asia/Almaty");
  return (
    <button className={cx("flex min-h-14 w-full items-center gap-3 px-1 py-2 text-left", voided && "opacity-50")} onClick={onClick}>
      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-surface-2 text-lg" aria-hidden>
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[15px] font-medium">{tx.description || title}</span>
        <span className="block truncate text-[12px] text-muted">
          {tx.description && title ? `${title} · ` : ""}
          {sub} · {time}
          {SOURCE_LABEL[tx.source] ? ` · ${SOURCE_LABEL[tx.source]}` : ""}
          {voided ? " · отменена" : ""}
        </span>
      </span>
      <span className={cx("num shrink-0 text-[15px] font-semibold", tone, voided && "line-through")}>{amount}</span>
    </button>
  );
}
