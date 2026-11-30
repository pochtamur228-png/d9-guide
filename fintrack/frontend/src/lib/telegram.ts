/** Обёртка над официальным Telegram WebApp SDK (telegram-web-app.js). */
type Haptic = "light" | "medium" | "heavy";

interface TgWebApp {
  initData: string;
  colorScheme?: "light" | "dark";
  version: string;
  ready(): void;
  expand(): void;
  setHeaderColor?(c: string): void;
  setBackgroundColor?(c: string): void;
  onEvent?(e: string, cb: () => void): void;
  showConfirm?(text: string, cb: (ok: boolean) => void): void;
  isVersionAtLeast?(v: string): boolean;
  HapticFeedback?: {
    impactOccurred(s: Haptic): void;
    notificationOccurred(t: "success" | "error" | "warning"): void;
  };
  disableVerticalSwipes?(): void;
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TgWebApp };
  }
}

export const tg: TgWebApp | undefined = window.Telegram?.WebApp;

export function initData(): string {
  return tg?.initData ?? "";
}

export function boot(): void {
  try {
    tg?.ready();
    tg?.expand();
    if (tg?.isVersionAtLeast?.("7.7")) tg.disableVerticalSwipes?.();
  } catch {
    /* вне Telegram */
  }
}

export function haptic(kind: "tap" | "success" | "error" = "tap"): void {
  try {
    if (kind === "tap") tg?.HapticFeedback?.impactOccurred("light");
    else tg?.HapticFeedback?.notificationOccurred(kind);
  } catch {
    /* нет поддержки */
  }
}

export function confirmDialog(text: string): Promise<boolean> {
  return new Promise((resolve) => {
    if (tg?.showConfirm && tg.isVersionAtLeast?.("6.2")) tg.showConfirm(text, (ok) => resolve(ok));
    else resolve(window.confirm(text));
  });
}

export function paintChrome(bg: string): void {
  try {
    if (tg?.isVersionAtLeast?.("6.1")) {
      tg.setHeaderColor?.(bg);
      tg.setBackgroundColor?.(bg);
    }
  } catch {
    /* старый клиент */
  }
}
