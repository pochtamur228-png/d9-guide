import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { fmtMoney } from "../lib/money";
import { haptic } from "../lib/telegram";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

export function Card({ children, className, onClick }: { children: ReactNode; className?: string; onClick?: () => void }) {
  return (
    <div className={cx("card p-4", onClick && "cursor-pointer active:opacity-80", className)} onClick={onClick}>
      {children}
    </div>
  );
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-2 mt-5 flex items-center justify-between px-1">
      <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted">{children}</h2>
      {action}
    </div>
  );
}

type BtnVariant = "primary" | "secondary" | "ghost" | "danger";
export function Button({
  variant = "primary",
  className,
  children,
  onClick,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: BtnVariant }) {
  const styles: Record<BtnVariant, string> = {
    primary: "bg-accent text-on-accent",
    secondary: "bg-surface-2 text-fg border border-line",
    ghost: "bg-transparent text-accent",
    danger: "bg-transparent text-expense border border-line",
  };
  return (
    <button
      className={cx(
        "min-h-11 rounded-xl px-4 text-[15px] font-semibold transition active:scale-[0.98] disabled:opacity-40",
        styles[variant],
        className,
      )}
      onClick={(e) => {
        haptic("tap");
        onClick?.(e);
      }}
      {...rest}
    >
      {children}
    </button>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  className,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  className?: string;
}) {
  return (
    <div className={cx("flex rounded-xl bg-surface-2 p-1", className)} role="tablist">
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={value === o.value}
          className={cx(
            "min-h-10 flex-1 rounded-lg px-2 text-[13px] font-semibold transition",
            value === o.value ? "bg-surface text-fg shadow-sm" : "text-muted",
          )}
          onClick={() => {
            haptic("tap");
            onChange(o.value);
          }}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Sheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    ref.current?.focus();
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center" role="dialog" aria-modal="true" aria-label={title}>
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div
        ref={ref}
        tabIndex={-1}
        className="safe-bottom relative max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-t-3xl border-t border-line bg-bg px-4 pt-3"
      >
        <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-line" />
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-lg font-bold">{title}</h3>
          <button className="min-h-11 min-w-11 text-2xl leading-none text-muted" onClick={onClose} aria-label="Закрыть">
            ×
          </button>
        </div>
        <div className="pb-4">{children}</div>
      </div>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="mb-3 block">
      <span className="mb-1 block text-[13px] font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[12px] text-muted">{hint}</span>}
    </label>
  );
}

export const inputCls =
  "min-h-11 w-full rounded-xl border border-line bg-surface px-3 text-fg placeholder:text-muted/70 focus:border-accent focus:outline-none";

export function Toggle({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <button
      role="switch"
      aria-checked={checked}
      className="flex min-h-12 w-full items-center justify-between gap-3 py-2 text-left"
      onClick={() => {
        haptic("tap");
        onChange(!checked);
      }}
    >
      <span>
        <span className="block text-[15px]">{label}</span>
        {hint && <span className="block text-[12px] text-muted">{hint}</span>}
      </span>
      <span className={cx("relative h-7 w-12 shrink-0 rounded-full transition", checked ? "bg-accent" : "bg-line")}>
        <span className={cx("absolute top-0.5 h-6 w-6 rounded-full bg-white shadow transition", checked ? "left-[22px]" : "left-0.5")} />
      </span>
    </button>
  );
}

export function Progress({ pct, level }: { pct: number; level?: "ok" | "warn" | "danger" | "over" }) {
  const color = level === "over" || level === "danger" ? "bg-expense" : level === "warn" ? "bg-warn" : "bg-income";
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
      <div className={cx("h-full rounded-full transition-all", color)} style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
    </div>
  );
}

export function Amount({
  value,
  currency = "KZT",
  tone,
  signed,
  className,
}: {
  value: string;
  currency?: string;
  tone?: "income" | "expense" | "transfer" | "muted";
  signed?: boolean;
  className?: string;
}) {
  const color = tone === "income" ? "text-income" : tone === "expense" ? "text-expense" : tone === "transfer" ? "text-transfer" : tone === "muted" ? "text-muted" : "";
  return <span className={cx("num whitespace-nowrap", color, className)}>{fmtMoney(value, currency, { signed })}</span>;
}

export function Spinner({ label = "Загрузка…" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 py-10 text-muted" role="status">
      <span className="h-5 w-5 animate-spin rounded-full border-2 border-line border-t-accent" />
      <span className="text-sm">{label}</span>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-xl bg-surface-2", className)} />;
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="card border-expense/40 p-4 text-sm" role="alert">
      <p className="mb-2 font-semibold text-expense">Что-то пошло не так</p>
      <p className="mb-3 text-muted">{message}</p>
      {onRetry && (
        <Button variant="secondary" onClick={onRetry}>
          Повторить
        </Button>
      )}
    </div>
  );
}

export function Empty({ icon, title, text, action }: { icon: string; title: string; text?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-10 text-center">
      <div className="mb-3 text-4xl" aria-hidden>
        {icon}
      </div>
      <p className="mb-1 font-semibold">{title}</p>
      {text && <p className="mb-4 text-sm text-muted">{text}</p>}
      {action}
    </div>
  );
}

export function Toast({ text, onDone }: { text: string | null; onDone: () => void }) {
  useEffect(() => {
    if (!text) return;
    const t = setTimeout(onDone, 2500);
    return () => clearTimeout(t);
  }, [text, onDone]);
  if (!text) return null;
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-24 z-[60] flex justify-center px-4" role="status" aria-live="polite">
      <div className="rounded-full bg-fg px-4 py-2 text-sm font-medium text-bg shadow-lg">{text}</div>
    </div>
  );
}

export const WALLET_ICON: Record<string, string> = { card: "💳", cash: "💵", savings: "🏦", other: "👛" };
export const WALLET_TYPE_NAME: Record<string, string> = { card: "Банковская карта", cash: "Наличные", savings: "Сбережения", other: "Другое" };
