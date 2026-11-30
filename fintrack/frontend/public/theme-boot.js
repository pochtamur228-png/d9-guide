// Тема до первой отрисовки, чтобы экран не мигал. Отдельный файл — из-за CSP (без inline-скриптов).
try {
  var t = localStorage.getItem("fintrack_theme") || "system";
  var tg = window.Telegram && window.Telegram.WebApp;
  var sys = tg && tg.colorScheme ? tg.colorScheme : matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = t === "system" ? sys : t;
} catch (e) {}
