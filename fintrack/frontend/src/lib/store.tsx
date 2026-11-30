/** Общие данные: кошельки, категории, настройки. Обновляются после любых изменений (version++). */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, type Category, type Settings, type Wallet } from "./api";
import { applyTheme } from "./theme";

interface Store {
  ready: boolean;
  error: ApiError | null;
  wallets: Wallet[]; // все, включая архивные
  activeWallets: Wallet[];
  categories: Category[];
  settings: Settings | null;
  version: number; // меняется после каждой записи — экраны перезагружают данные
  refresh: () => Promise<void>;
  bump: () => void;
  walletName: (id: number | null | undefined) => string;
  category: (id: number | null | undefined) => Category | undefined;
  setSettings: (s: Settings) => void;
}

const Ctx = createContext<Store | null>(null);

export function StoreProvider({ children }: { children: ReactNode }) {
  const [wallets, setWallets] = useState<Wallet[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [settings, setSettingsState] = useState<Settings | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [version, setVersion] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const [me, ws, cs] = await Promise.all([
        api<{ settings: Settings }>("/me"),
        api<Wallet[]>("/wallets?include_archived=true"),
        api<Category[]>("/categories?include_archived=true"),
      ]);
      setSettingsState(me.settings);
      applyTheme(me.settings.theme);
      setWallets(ws);
      setCategories(cs);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "error", "Ошибка загрузки"));
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const bump = useCallback(() => {
    setVersion((v) => v + 1);
    void refresh();
  }, [refresh]);

  const value = useMemo<Store>(() => {
    const byId = new Map(wallets.map((w) => [w.id, w]));
    const catById = new Map(categories.map((c) => [c.id, c]));
    return {
      ready,
      error,
      wallets,
      activeWallets: wallets.filter((w) => w.is_active),
      categories,
      settings,
      version,
      refresh,
      bump,
      walletName: (id) => (id != null ? (byId.get(id)?.name ?? "—") : "—"),
      category: (id) => (id != null ? catById.get(id) : undefined),
      setSettings: (s) => {
        setSettingsState(s);
        applyTheme(s.theme);
      },
    };
  }, [wallets, categories, settings, ready, error, version, refresh, bump]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useStore(): Store {
  const s = useContext(Ctx);
  if (!s) throw new Error("StoreProvider missing");
  return s;
}

/** Загрузка данных экрана с перезагрузкой при изменениях (store.version). */
export function useLoad<T>(path: string | null, deps: unknown[] = []) {
  const { version } = useStore();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    setLoading(true);
    api<T>(path)
      .then((d) => {
        if (alive) {
          setData(d);
          setError(null);
        }
      })
      .catch((e: unknown) => alive && setError(e instanceof ApiError ? e.message : "Ошибка загрузки"))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, version, tick, ...deps]);

  return { data, error, loading, reload: () => setTick((t) => t + 1) };
}
