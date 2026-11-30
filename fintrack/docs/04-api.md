# 04. API

Базовый путь: `/api/v1`. Все эндпоинты требуют `Authorization: tma <initData>` владельца (см. `05-security.md`).
Суммы в JSON — строки в тенге с двумя знаками (`"4500.00"`), на вход также принимаются числа и строки вроде `"4 500"` или `"4500,5"`. Даты — ISO 8601. Ошибки отдаются как `{"error": "<код>", "detail": "<понятный текст на русском>"}`.

Статус: ✅ реализовано и покрыто тестами, 🔜 запланировано (номер фазы).

## Служебное
| Метод | Путь | Описание | Статус |
|---|---|---|---|
| GET | `/healthz` | Проверка живости (без авторизации, без данных) | ✅ |
| GET | `/api/v1/me` | Проверка входа и настройки владельца | ✅ |
| PATCH | `/api/v1/settings` | Тема, уведомления, порог крупной траты | ✅ |
| GET | `/api/v1/system/integrity` | Сверка кэша остатков с проводками | ✅ |

## Кошельки
| Метод | Путь | Описание | Статус |
|---|---|---|---|
| GET | `/wallets?include_archived=` | Список с остатками | ✅ |
| POST | `/wallets` | Создать (имя, тип, валюта, начальный остаток, псевдонимы) | ✅ |
| PATCH | `/wallets/{id}` | Изменить имя, тип, начальный остаток, псевдонимы, порядок | ✅ |
| POST | `/wallets/{id}/archive`, `/unarchive` | Архив без потери истории | ✅ |
| POST | `/wallets/{id}/reconcile` | `{actual, confirm}`: без `confirm` показывает расхождение, с `confirm=true` создаёт корректировку | ✅ |
| GET | `/wallets/{id}/reconciliations` | История сверок | ✅ |

## Категории
| GET | `/categories` | ✅ |
|---|---|---|
| POST | `/categories` | ✅ |
| PATCH | `/categories/{id}` (имя, иконка, архив) | ✅ |

## Операции
| Метод | Путь | Описание | Статус |
|---|---|---|---|
| GET | `/transactions` | Фильтры: `date_from, date_to, kind, wallet_id, category_id, q, include_voided`; пагинация `limit, before_id` | ✅ |
| POST | `/transactions` | Создать. Заголовок `Idempotency-Key` | ✅ |
| GET | `/transactions/{id}` | Одна операция с проводками | ✅ |
| PUT | `/transactions/{id}` | Правка; в теле `version` (иначе 409) | ✅ |
| DELETE | `/transactions/{id}` | Отмена (void) | ✅ |
| POST | `/transactions/{id}/restore` | Отменить отмену | ✅ |
| GET | `/transactions/{id}/audit` | История изменений | ✅ |
| POST | `/parse` | Фраза → черновики операций (тот же разборщик, что у бота) | 🔜 Ф3 |

Тело создания:
```json
{"kind": "expense", "amount": "4500", "wallet_id": 1, "category_id": 5,
 "occurred_at": "2026-11-30T12:00:00+05:00", "description": "Продукты"}
{"kind": "transfer", "amount": "20000", "wallet_id": 1, "to_wallet_id": 2,
 "to_amount": null}
```
`to_amount` нужен только при переводе между разными валютами.

## Аналитика и дашборд
| Метод | Путь | Описание | Статус |
|---|---|---|---|
| GET | `/dashboard?period=day\|week\|month\|year` | Остатки, «свободно», доход, расход, сбережения за период, последние операции, бюджеты, цели, индекс | ✅ |
| GET | `/analytics/summary?period=&date=` | Доход, расход, сбережения, норма сбережений, средний расход в день, крупнейшая операция, топ-категория, сравнение с прошлым периодом | ✅ |
| GET | `/analytics/timeseries?period=&date=` | Доход и расход по дням (день, неделя, месяц) или по месяцам (год) | ✅ |
| GET | `/analytics/categories?period=&date=&kind=` | Разбивка по категориям с долями | ✅ |
| GET | `/analytics/wallets?period=&date=` | Сравнение кошельков: остаток, приход, расход за период | ✅ |
| GET | `/analytics/balance?period=&date=` | Динамика чистого капитала на конец каждого дня | ✅ |

## Бюджеты, цели, коуч ✅
| Метод | Путь | Описание |
|---|---|---|
| GET | `/budgets?month=YYYY-MM` | Бюджеты месяца: лимит, потрачено, остаток, %, уровень (ok/warn/danger/over); траты вне бюджетов |
| PUT | `/budgets` | `{month, category_id \| null, limit}` — создать или изменить (null — общий бюджет месяца) |
| DELETE | `/budgets/{id}` | Удалить |
| POST | `/budgets/copy` | `{from_month, to_month}` — скопировать, существующие не перезаписываются |
| GET | `/budgets/suggestions?month=` | Средние траты за прошлые полные месяцы (без истории — пусто) |
| GET/POST | `/goals` | Цели с прогрессом, рекомендуемым взносом и тем, где лежат деньги; предупреждение, если отложенное потрачено |
| PATCH | `/goals/{id}` | Имя, сумма, дата (`clear_target_date`) |
| POST | `/goals/{id}/contributions` | `{wallet_id, amount}`: `+` отложить, `−` снять. Сумма резервов на кошельке ≤ его остатка |
| GET | `/goals/{id}/contributions` | История |
| POST | `/goals/{id}/archive` | Архив, резервы снимаются записями с минусом |
| GET | `/coach/insights` | Советы с цифрами (evidence); при малой истории — только факты и «недостаточно данных» |
| GET | `/score` | Индекс 0–100, факторы, веса, пояснения, оговорка |

## Импорт ✅
| Метод | Путь | Описание |
|---|---|---|
| POST | `/imports/koshelek` | `{backup, confirm}`: перенос из Кошелька (без confirm — предпросмотр) |
| POST | `/imports` | multipart: `file` (.csv/.xlsx, до 5 МБ), `wallet_id` → партия в статусе `preview` с колонками и строками |
| GET | `/imports` | История импорта |
| GET | `/imports/{id}` | Партия и строки (`offset`, `limit`) |
| PUT | `/imports/{id}/mapping` | Колонки: `date_col, date_format, mode (signed\|split), amount_col \| income_col+expense_col, description_cols, invert` |
| PATCH | `/imports/{id}/rows` | `{rows: [{id, decision?, kind?, to_wallet_id?, category_id?}]}` |
| POST | `/imports/{id}/commit` | Запись одной транзакцией БД; повтор ничего не дублирует |
| POST | `/imports/{id}/cancel` | Отмена, содержимое выписки удаляется |

## Банки ✅ (только чтение)
| GET | `/banking/providers` | Провайдеры и статус доступа (сейчас у всех «нет официального доступа») |
|---|---|---|
| GET | `/banking/connections` | Подключения (пока пусто) |

## Бот и уведомления ✅
| POST | `/telegram/webhook/{path_secret}` | Вебхук Telegram. Нужен секрет в пути и заголовок `X-Telegram-Bot-Api-Secret-Token`, иначе 404 |
|---|---|---|
| POST | `/internal/cron/{secret}` | Запуск плановых уведомлений извне (если нет worker). Снаружи закрыт Caddy, по умолчанию выключен |
