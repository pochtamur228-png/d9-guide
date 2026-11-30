import { useCallback, useEffect, useState } from "react";
import { TxForm } from "./components/TxForm";
import { Button, Spinner, Toast, cx } from "./components/ui";
import type { Tx } from "./lib/api";
import { StoreProvider, useStore } from "./lib/store";
import { haptic, initData } from "./lib/telegram";
import { watchSystemTheme } from "./lib/theme";
import { Analytics } from "./screens/Analytics";
import { Dashboard } from "./screens/Dashboard";
import { Goals } from "./screens/Goals";
import { Settings } from "./screens/Settings";
import { Transactions } from "./screens/Transactions";

type Tab = "dashboard" | "transactions" | "analytics" | "goals" | "settings";
const TABS: { id: Tab; label: string; icon: string; title: string }[] = [
  { id: "dashboard", label: "Главная", icon: "◉", title: "FINTRACK" },
  { id: "transactions", label: "Операции", icon: "☰", title: "Операции" },
  { id: "analytics", label: "Аналитика", icon: "▤", title: "Аналитика" },
  { id: "goals", label: "Цели", icon: "◎", title: "Цели и бюджеты" },
  { id: "settings", label: "Настройки", icon: "⚙", title: "Настройки" },
];

function Gate({ icon, title, text }: { icon: string; title: string; text: string }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center px-8 text-center">
      <div className="mb-4 text-5xl" aria-hidden>{icon}</div>
      <h1 className="mb-2 text-xl font-bold">{title}</h1>
      <p className="text-sm text-muted">{text}</p>
    </div>
  );
}

function Shell() {
  const { ready, error, settings, refresh } = useStore();
  const [tab, setTab] = useState<Tab>("dashboard");
  const [form, setForm] = useState<{ open: boolean; tx: Tx | null }>({ open: false, tx: null });
  const [toast, setToast] = useState<string | null>(null);
  const done = useCallback((m: string) => setToast(m), []);
  const clearToast = useCallback(() => setToast(null), []);

  useEffect(() => {
    const stop = watchSystemTheme(() => settings?.theme ?? "system");
    return () => stop();
  }, [settings?.theme]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [tab]);

  if (!ready) return <Spinner label="Загружаю ваши финансы…" />;
  if (error?.status === 403) return <Gate icon="🔒" title="Это личное приложение" text="Доступ есть только у владельца. Ваш аккаунт не подходит." />;
  if (error) {
    return (
      <div className="px-6">
        <Gate icon="⚠️" title="Не удалось загрузить" text={error.message} />
        <Button className="w-full" onClick={() => void refresh()}>Повторить</Button>
      </div>
    );
  }

  const openTx = (tx: Tx) => setForm({ open: true, tx });
  const current = TABS.find((t) => t.id === tab)!;
  return (
    <div className="mx-auto min-h-screen max-w-xl">
      <header className="sticky top-0 z-30 bg-bg/90 px-4 pb-2 pt-3 backdrop-blur">
        <h1 className="text-[22px] font-bold tracking-tight">{current.title}</h1>
      </header>
      <main className="px-4 pb-32">
        {tab === "dashboard" && <Dashboard onOpenTx={openTx} onGo={setTab} />}
        {tab === "transactions" && <Transactions onOpenTx={openTx} />}
        {tab === "analytics" && <Analytics />}
        {tab === "goals" && <Goals onDone={done} />}
        {tab === "settings" && <Settings onDone={done} />}
      </main>
      {(tab === "dashboard" || tab === "transactions") && (
        <button
          className="fixed bottom-24 right-[max(1rem,calc(50%-17rem))] z-40 flex h-14 w-14 items-center justify-center rounded-full bg-accent text-3xl text-on-accent shadow-lg active:scale-95"
          onClick={() => { haptic("tap"); setForm({ open: true, tx: null }); }}
          aria-label="Добавить операцию"
        >
          +
        </button>
      )}
      <nav className="safe-bottom fixed inset-x-0 bottom-0 z-40 border-t border-line bg-surface/95 backdrop-blur" aria-label="Разделы">
        <div className="mx-auto flex max-w-xl">
          {TABS.map((t) => (
            <button
              key={t.id}
              className={cx("flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-[11px] font-medium", tab === t.id ? "text-accent" : "text-muted")}
              onClick={() => { haptic("tap"); setTab(t.id); }}
              aria-current={tab === t.id ? "page" : undefined}
            >
              <span className="text-lg leading-none" aria-hidden>{t.icon}</span>
              {t.label}
            </button>
          ))}
        </div>
      </nav>
      <TxForm open={form.open} tx={form.tx} onClose={() => setForm({ open: false, tx: null })} onSaved={done} />
      <Toast text={toast} onDone={clearToast} />
    </div>
  );
}

export function App() {
  if (!initData()) {
    return <Gate icon="📱" title="Откройте через Telegram" text="FINTRACK работает внутри Telegram: откройте своего бота и нажмите кнопку «FINTRACK» слева от поля ввода." />;
  }
  return (
    <StoreProvider>
      <Shell />
    </StoreProvider>
  );
}
