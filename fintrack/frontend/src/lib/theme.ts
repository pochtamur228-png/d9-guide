import { paintChrome, tg } from "./telegram";

export type ThemePref = "dark" | "light" | "system";

export function resolveTheme(pref: ThemePref): "dark" | "light" {
  if (pref !== "system") return pref;
  if (tg?.colorScheme) return tg.colorScheme;
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function applyTheme(pref: ThemePref): void {
  const t = resolveTheme(pref);
  document.documentElement.dataset.theme = t;
  try {
    localStorage.setItem("fintrack_theme", pref);
  } catch {
    /* приватный режим */
  }
  paintChrome(t === "dark" ? "#0b0d10" : "#f4f5f7");
}

/** При смене темы в самом Telegram — следуем, если выбрано «как в системе». */
export function watchSystemTheme(getPref: () => ThemePref): () => void {
  const handler = () => {
    if (getPref() === "system") applyTheme("system");
  };
  tg?.onEvent?.("themeChanged", handler);
  const mq = window.matchMedia("(prefers-color-scheme: light)");
  mq.addEventListener?.("change", handler);
  return () => mq.removeEventListener?.("change", handler);
}

/** Цвета для графиков берём из CSS-переменных текущей темы. */
export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
