/**
 * Проверка интерфейса FINTRACK в браузере (Playwright): устройства × темы × экраны.
 *   - нет горизонтального скролла;
 *   - нажимаемые элементы не меньше 40×40 px (рекомендация iOS/Android — 44/48);
 *   - нет ошибок JavaScript в консоли;
 *   - чужой Telegram-аккаунт видит «Это личное приложение»;
 *   - сценарий: добавить расход → баланс уменьшился → отменить → баланс вернулся.
 *
 * Запуск (бэкенд на :8000 с тестовыми данными, `npx vite preview` на :4173):
 *   FINTRACK_BOT_TOKEN=... FINTRACK_OWNER_TELEGRAM_ID=... node e2e/ui-check.cjs [папка-для-скриншотов]
 * Нужен Playwright (в окружении разработки он установлен глобально: NODE_PATH=$(npm root -g)).
 */
const { chromium, devices } = require("playwright");
const crypto = require("crypto");

const BASE = process.env.FINTRACK_E2E_URL || "http://localhost:4173/";
const TOKEN = process.env.FINTRACK_BOT_TOKEN;
const OWNER = Number(process.env.FINTRACK_OWNER_TELEGRAM_ID);
const OUT = process.argv[2] || null;
if (!TOKEN || !OWNER) throw new Error("FINTRACK_BOT_TOKEN и FINTRACK_OWNER_TELEGRAM_ID обязательны");

function initData(uid) {
  const f = { auth_date: String(Math.floor(Date.now() / 1000)), user: JSON.stringify({ id: uid, first_name: "E2E" }) };
  const dcs = Object.keys(f).sort().map((k) => `${k}=${f[k]}`).join("\n");
  const secret = crypto.createHmac("sha256", "WebAppData").update(TOKEN).digest();
  return new URLSearchParams({ ...f, hash: crypto.createHmac("sha256", secret).update(dcs).digest("hex") }).toString();
}

const DEVICES = ["iPhone SE", "iPhone 13", "Pixel 7", "Galaxy S8"];
const TABS = ["Главная", "Операции", "Аналитика", "Цели", "Настройки"];
const problems = [];

async function open(browser, device, scheme, uid = OWNER) {
  const ctx = await browser.newContext({ ...devices[device], colorScheme: scheme, locale: "ru-RU", timezoneId: "Asia/Almaty", ignoreHTTPSErrors: BASE.startsWith("https://localhost") });
  const p = await ctx.newPage();
  const tag = `${device}/${scheme}`;
  p.on("pageerror", (e) => problems.push(`[${tag}] JS: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of 40[13]/.test(m.text()) && problems.push(`[${tag}] console: ${m.text()}`));
  await p.route("https://telegram.org/**", (r) => r.fulfill({ contentType: "application/javascript", body: "" }));
  await p.addInitScript(([d, s]) => {
    window.Telegram = { WebApp: { initData: d, colorScheme: s, version: "8.0", ready() {}, expand() {}, isVersionAtLeast: () => true,
      setHeaderColor() {}, setBackgroundColor() {}, onEvent() {}, disableVerticalSwipes() {}, showConfirm: (t, cb) => cb(true),
      HapticFeedback: { impactOccurred() {}, notificationOccurred() {} } } };
    try { localStorage.setItem("fintrack_theme", "system"); } catch (e) {}
  }, [initData(uid), scheme]);
  await p.goto(BASE);
  return { ctx, p, tag };
}

async function checkScreen(p, tag, screen) {
  const r = await p.evaluate(() => {
    const overflow = document.documentElement.scrollWidth - window.innerWidth;
    const small = [];
    for (const el of document.querySelectorAll("button, select, input:not([type=hidden]), a, [role=switch], [role=tab]")) {
      const b = el.getBoundingClientRect();
      if (!b.width || !b.height || getComputedStyle(el).visibility === "hidden") continue;
      if (el.closest("[aria-hidden=true]")) continue;
      if (Math.min(b.width, b.height) < 40) small.push(`${el.tagName.toLowerCase()} «${(el.innerText || el.getAttribute("aria-label") || el.type || "").trim().slice(0, 30)}» ${Math.round(b.width)}×${Math.round(b.height)}`);
    }
    return { overflow, small: [...new Set(small)] };
  });
  if (r.overflow > 1) problems.push(`[${tag}] ${screen}: горизонтальный скролл на ${r.overflow}px`);
  for (const s of r.small) problems.push(`[${tag}] ${screen}: мелкая цель нажатия ${s}`);
}

(async () => {
  const browser = await chromium.launch();
  let checked = 0;
  for (const device of DEVICES) {
    for (const scheme of ["dark", "light"]) {
      const { ctx, p, tag } = await open(browser, device, scheme);
      await p.waitForSelector("text=Всего на счетах", { timeout: 15000 });
      for (const tab of TABS) {
        await p.getByRole("navigation").getByRole("button", { name: tab }).click();
        await p.waitForTimeout(700);
        await checkScreen(p, tag, tab);
        if (OUT && device === "iPhone SE") await p.screenshot({ path: `${OUT}/se-${scheme}-${tab}.png`, fullPage: true });
        checked++;
      }
      // формы-шторки
      await p.getByRole("navigation").getByRole("button", { name: "Главная" }).click();
      await p.getByLabel("Добавить операцию").click();
      await p.waitForTimeout(400);
      await checkScreen(p, tag, "Форма операции");
      await ctx.close();
    }
  }
  // сценарий баланса
  const { ctx, p } = await open(browser, "iPhone 13", "dark");
  await p.waitForSelector("text=Всего на счетах");
  const bal = () => p.locator("text=Всего на счетах").locator("xpath=following-sibling::p[1]").innerText();
  const before = await bal();
  await p.getByLabel("Добавить операцию").click();
  await p.getByRole("dialog").locator("input[inputmode=decimal]").first().fill("1 234,50");
  await p.getByRole("dialog").getByRole("button", { name: /Транспорт/ }).click();
  await p.getByRole("dialog").getByPlaceholder("Необязательно").fill("e2e-проверка");
  await p.getByRole("dialog").getByRole("button", { name: "Сохранить", exact: true }).click();
  await p.waitForSelector("text=Записано");
  await p.waitForTimeout(800);
  const mid = await bal();
  await p.locator("text=e2e-проверка").first().click();
  await p.getByRole("dialog").getByRole("button", { name: "Отменить операцию" }).click();
  await p.waitForSelector("text=Операция отменена");
  await p.waitForTimeout(800);
  const after = await bal();
  const num = (s) => Number(s.replace(/[^\d,]/g, "").replace(",", "."));
  if (Math.round((num(before) - num(mid)) * 100) !== 123450) problems.push(`Сценарий: баланс ${before} → ${mid}, ожидалось −1 234,50`);
  if (after !== before) problems.push(`Сценарий: после отмены ${after}, ожидалось ${before}`);
  await ctx.close();
  // чужой аккаунт
  const s = await open(browser, "iPhone 13", "light", OWNER + 1);
  await s.p.waitForSelector("text=Это личное приложение", { timeout: 15000 });
  await s.ctx.close();
  await browser.close();
  console.log(`Проверено экранов: ${checked} (${DEVICES.length} устройства × 2 темы × ${TABS.length})`);
  console.log(`Сценарий баланса: ${before} → ${mid} → ${after}`);
  if (problems.length) {
    console.log(`ПРОБЛЕМЫ (${problems.length}):\n` + problems.join("\n"));
    process.exit(1);
  }
  console.log("Проблем не найдено");
})().catch((e) => { console.error("E2E FAILED:", e.message); process.exit(1); });
