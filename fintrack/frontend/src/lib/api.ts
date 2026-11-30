/** Клиент API FINTRACK. Каждый запрос подписан initData Telegram (проверяется на сервере). */
import { initData } from "./telegram";

export type Period = "day" | "week" | "month" | "year";
export type Kind = "income" | "expense" | "transfer" | "adjustment";
export type WalletType = "card" | "cash" | "savings" | "other";

export interface Wallet {
  id: number;
  name: string;
  type: WalletType;
  currency: string;
  opening_balance: string;
  current_balance: string;
  aliases: string[];
  sort_order: number;
  is_active: boolean;
  created_at: string;
  archived_at: string | null;
}

export interface Category {
  id: number;
  code: string;
  name: string;
  kind: "income" | "expense";
  icon: string;
  is_system: boolean;
  is_archived: boolean;
  sort_order: number;
}

export interface Tx {
  id: number;
  kind: Kind;
  status: "posted" | "voided";
  occurred_at: string;
  amount: string;
  currency: string;
  wallet_id: number;
  to_wallet_id: number | null;
  to_amount: string | null;
  category_id: number | null;
  description: string;
  source: string;
  version: number;
  created_at: string;
  updated_at: string;
  voided_at: string | null;
}

export interface Settings {
  theme: "dark" | "light" | "system";
  base_currency: string;
  timezone: string;
  notify_daily: boolean;
  notify_weekly: boolean;
  notify_monthly: boolean;
  notify_budget: boolean;
  notify_goals: boolean;
  notify_large_expense: boolean;
  large_expense_threshold: string;
  daily_summary_time: string;
}

export interface Summary {
  period: Period;
  start: string;
  end: string;
  currency: string;
  income: string;
  expense: string;
  net: string;
  adjustments: string;
  transactions_count: number;
  savings_rate: number | null;
  avg_daily_expense: string | null;
  days_elapsed: number;
  largest_expense: { transaction_id: number; amount: string; description: string; category_id: number } | null;
  top_category: CategoryShare | null;
  previous: {
    start: string;
    end: string;
    income: string;
    expense: string;
    net: string;
    income_change_pct: number | null;
    expense_change_pct: number | null;
  };
}

export interface CategoryShare {
  category_id: number;
  code: string;
  name: string;
  icon: string;
  amount: string;
  count: number;
  share_pct: number;
}

export interface BudgetItem {
  id: number;
  category_id: number | null;
  name: string;
  icon: string;
  limit: string;
  spent: string;
  left: string;
  pct: number;
  level: "ok" | "warn" | "danger" | "over";
}

export interface Goal {
  id: number;
  name: string;
  status: "active" | "achieved" | "archived";
  currency: string;
  target: string;
  current: string;
  left: string;
  pct: number;
  target_date: string | null;
  monthly: string | null;
  overdue: boolean;
  wallets: { wallet_id: number; name: string; amount: string }[];
}

export interface Dashboard {
  currency: string;
  total_balance: string;
  reserved_for_goals: string;
  available: string;
  other_currencies: Record<string, string>;
  wallets: { id: number; name: string; type: WalletType; currency: string; balance: string }[];
  summary: Summary;
  recent_transactions: Tx[];
  budgets: BudgetItem[];
  goals: Goal[];
  score: number | null;
}

export interface Insight {
  id: string;
  level: "info" | "warning" | "good";
  title: string;
  text: string;
  evidence: Record<string, unknown>;
}

export interface ScoreFactor {
  id: string;
  name: string;
  base_weight: number;
  weight: number;
  value: number | null;
  points: number;
  explanation: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

function messageFrom(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string" && d !== "unauthorized" && d !== "forbidden") return d;
    if (Array.isArray(d) && d.length) return d.map((x) => (x as { message?: string }).message ?? "").join("; ");
  }
  if (status === 401) return "Сессия Telegram истекла. Закройте и откройте приложение заново.";
  if (status === 403) return "Нет доступа: это личное приложение владельца.";
  if (status === 429) return "Слишком много запросов. Подождите минуту.";
  return "Не удалось выполнить запрос. Проверьте интернет и попробуйте ещё раз.";
}

export async function api<T>(path: string, opts: { method?: string; body?: unknown; idempotencyKey?: string } = {}): Promise<T> {
  const headers: Record<string, string> = { Authorization: `tma ${initData()}` };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "network", "Нет соединения с сервером. Проверьте интернет.");
  }
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const code = body && typeof body === "object" && "error" in body ? String((body as { error: unknown }).error) : "error";
    throw new ApiError(res.status, code, messageFrom(body, res.status));
  }
  return body as T;
}

/** Загрузка файла (multipart). */
export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, { method: "POST", headers: { Authorization: `tma ${initData()}` }, body: form });
  } catch {
    throw new ApiError(0, "network", "Нет соединения с сервером. Проверьте интернет.");
  }
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const code = body && typeof body === "object" && "error" in body ? String((body as { error: unknown }).error) : "error";
    throw new ApiError(res.status, code, res.status === 413 ? "Файл слишком большой" : messageFrom(body, res.status));
  }
  return body as T;
}

export interface ImportMapping {
  date_col: number | null;
  date_format: string | null;
  mode: "signed" | "split";
  amount_col: number | null;
  income_col: number | null;
  expense_col: number | null;
  description_cols: number[];
  invert: boolean;
}

export interface ImportRow {
  id: number;
  row_no: number;
  cells: string[];
  occurred_at: string | null;
  amount: string | null;
  description: string;
  kind: "income" | "expense" | "transfer" | null;
  to_wallet_id: number | null;
  category_id: number | null;
  category: string | null;
  category_auto: boolean;
  decision: "import" | "skip";
  error: string | null;
  duplicate_reason: string | null;
  transaction_id: number | null;
}

export interface ImportBatch {
  id: number;
  filename: string;
  format: string;
  status: "preview" | "committed" | "cancelled";
  wallet_id: number;
  wallet: string;
  currency: string;
  total_rows: number;
  to_import: number;
  to_skip: number;
  duplicate_rows: number;
  error_rows: number;
  imported_rows: number;
  created_at: string;
  committed_at: string | null;
  headers?: string[];
  mapping?: ImportMapping;
  date_formats?: string[];
  rows?: ImportRow[];
  same_file_imported_before?: boolean;
}

export function newIdempotencyKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? `app-${crypto.randomUUID()}`
    : `app-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
