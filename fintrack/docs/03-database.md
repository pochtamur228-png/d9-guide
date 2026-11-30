# 03. База данных

PostgreSQL 16. Все суммы — `BIGINT` в тиынах (`*_minor`). Время — `timestamptz`. Схема создаётся миграцией `backend/alembic/versions/0001_initial.py`.

Мультипользовательской инфраструктуры нет: нет таблицы пользователей и нет `user_id` в таблицах. Владелец один, его ID задаётся переменной окружения.

## Таблицы

### owner_settings (одна строка, `id = 1`, CHECK)
Тема (`dark` / `light` / `system`), базовая валюта, часовой пояс, настройки уведомлений (`notify_daily`, `notify_weekly`, `notify_monthly`, `notify_budget`, `notify_goals`, `notify_large_expense`), порог крупной траты, время ежедневной сводки, Telegram chat id для уведомлений.

### wallets
`id, name, type (card|cash|savings|other), currency CHAR(3), opening_balance_minor, current_balance_minor, aliases TEXT[], sort_order, is_active, archived_at, created_at, updated_at`.
- Имя уникально среди активных кошельков (частичный уникальный индекс).
- `aliases` — слова, по которым бот узнаёт кошелёк («каспи», «kaspi», «нал»).
- Номеров карт, CVV, PIN и паролей нет и не будет.
- Архивация не удаляет операции. Удалить кошелёк с операциями нельзя (`ON DELETE RESTRICT`).

### categories
`id, code (уникальный), name, kind (income|expense), icon, is_system, is_archived, sort_order`.
Системные категории из ТЗ создаются миграцией. Свои категории можно добавлять. Переводы и корректировки категорий не имеют.

### transactions
`id, kind (income|expense|transfer|adjustment), status (posted|voided), occurred_at, category_id, description, source (manual|bot|import|legacy|banking), import_batch_id, external_id, idempotency_key, fingerprint, version, created_at, updated_at, voided_at`.

Ограничения:
- `category_id` обязателен для income/expense и запрещён для transfer/adjustment (CHECK).
- Категория должна быть того же вида, что и операция (проверка в триггере).
- `idempotency_key` уникален; `(source, external_id)` уникален.
- Индексы: `(status, occurred_at)`, `(category_id, occurred_at)`, `fingerprint`.

### transaction_entries
`id, transaction_id → transactions ON DELETE CASCADE, wallet_id → wallets RESTRICT, amount_minor (≠ 0), currency`.
Валюта проводки должна совпадать с валютой кошелька (триггер).

**Отложенный триггер целостности** (`DEFERRABLE INITIALLY DEFERRED`, проверяется при COMMIT):
| Вид | Требование |
|---|---|
| income | ровно 1 проводка, `> 0` |
| expense | ровно 1 проводка, `< 0` |
| transfer | ровно 2 проводки, разные кошельки, одна `< 0`, одна `> 0`; при одной валюте сумма = 0 |
| adjustment | ровно 1 проводка |

### transaction_audit_log (неизменяемая)
`id, transaction_id, action (create|update|void|restore), actor (app|bot|import|legacy|system), before JSONB, after JSONB, created_at`. Триггер запрещает UPDATE и DELETE.

### reconciliations
`id, wallet_id, calculated_minor, actual_minor, difference_minor, adjustment_transaction_id, created_at`. Каждая сверка сохраняется, даже если корректировка не создавалась. История не переписывается: расхождение закрывается новой операцией `adjustment` только после подтверждения.

### budgets
`id, month (DATE, первое число), category_id (NULL = общий бюджет месяца), limit_minor > 0, currency, created_at, updated_at`.
Уникальность: `(month, category_id)` и отдельно один общий бюджет на месяц (частичный индекс).

### financial_goals / goal_contributions
- `financial_goals`: `id, name, target_minor > 0, currency, target_date, status (active|achieved|archived), created_at, updated_at`.
- `goal_contributions`: `id, goal_id, wallet_id, amount_minor ≠ 0, note, created_at`. Текущая сумма цели = Σ взносов. Инвариант «Σ резервов по кошельку ≤ остаток» проверяет сервис.

### notifications
`id, kind, period_key, payload JSONB, status (pending|sent|failed|skipped), scheduled_for, sent_at, error`. `UNIQUE(kind, period_key)` защищает от дублей: например, `budget_90:food:2026-11` уходит один раз.

### import_batches / import_rows
- `import_batches`: `id, filename, file_sha256, wallet_id, source_format (csv|xlsx|koshelek_json|banking), mapping JSONB, status (preview|committed|cancelled), counts, created_at, committed_at`.
- `import_rows`: `id, batch_id, row_no, raw JSONB, occurred_at, amount_minor, description, kind (income|expense|transfer), category_id, category_auto, to_wallet_id, external_key, duplicate_reason, decision (import|skip), error, transaction_id` (миграция 0002). У отменённых импортов строки удаляются.

### bot_pending_actions
`id UUID, chat_id, message_id, payload JSONB, status (pending|confirmed|cancelled|expired), transaction_ids, created_at, expires_at`. Это черновики из бота, которые ждут кнопки «Сохранить».

### banking_connections / banking_sync_logs
- `banking_connections`: `id, provider, display_name, wallet_id, status (not_configured|pending|active|error|revoked), external_account_ref, consent_expires_at, token_ciphertext BYTEA, last_sync_at, last_error, created_at, updated_at`. В первом релизе пустая. `token_ciphertext` — только для будущих официальных OAuth-токенов, зашифрованных ключом приложения. Паролей банка здесь нет.
- `banking_sync_logs`: `id, connection_id, started_at, finished_at, status, fetched, imported, duplicates, error`.

## Перенос из Кошелька (`money/`)

Источник — JSON из «Настройки → Резервная копия». Эндпоинт `POST /api/v1/imports/koshelek` сначала показывает предпросмотр и проводит перенос только после подтверждения. Повторный перенос не создаёт дублей (`source = legacy`, `external_id = koshelek:<id>`).

| Кошелёк (`k`) | FINTRACK |
|---|---|
| первая сверка `fix` с `init` | начальный остаток кошелька «Наличные» |
| `in` | `income`, категория по таблице ниже |
| `out` | `expense`, категория по таблице ниже; рабочие траты получают пометку «[по работе]» в описании |
| `save` | `transfer` «Наличные» → «Копилка (наличные)» |
| `take` | `transfer` «Копилка (наличные)» → «Наличные» |
| `back` | `income`, категория «Возврат рабочих расходов» |
| `fix` (не первая) | `adjustment` на `d` (разница сверки) |

Категории: `food → food`, `transport → transport`, `home → housing`, `phone → utilities`, `health → healthcare`, `clothes → clothing`, `fun → entertainment`, `other → other_expense`, `salary/bonus → salary`, `side → freelance`, `giftin → gifts`, `debtback → debt_repayment`, `otherin/sell → other_income`. Категорий, которых нет в ТЗ, переносятся как пользовательские с теми же названиями: «Кафе и перекусы», «Сигареты и алкоголь», «Уход за собой», «Подарки», «Семье и помощь», «Дал в долг», «Взял в долг», «Возврат рабочих расходов».

Суммы ×100 (тенге → тиыны). Время из миллисекунд переводится в `timestamptz`.
