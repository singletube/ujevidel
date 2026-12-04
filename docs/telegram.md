# Telegram-бот

Документ описывает бота «УжеВидел»: настройку, привязку аккаунта, команды,
уведомления, премиум-гейт, модель данных, безопасность и запуск в проде.

## 1. Зачем нужен бот

Бот закрывает сценарий «что посмотреть вечером» без открытия сайта:

- `/recommend` — персональная подборка по вкусу и вайбу;
- `/random` — случайный непросмотренный фильм;
- `/status` — подписка, привязка и состояние уведомлений;
- `/unlink` — отвязать Telegram.

Кроме команд бот присылает события, которые легко пропустить на сайте:

- партнёр присоединился к паре;
- в паре случился мэтч — оба выбрали один фильм;
- начислен реферальный бонус;
- подписка заканчивается в ближайшие три дня.

Бот работает **отдельным процессом** и общается с Telegram через Bot API по
long polling (`getUpdates`). Ему не нужен публичный HTTPS, домен и вебхуки.
Он использует ту же PostgreSQL и те же ML-модели, что и API. В том же процессе
раз в час работает фоновая проверка окончания подписок.

## 2. Настройка

1. Создайте бота у [@BotFather](https://t.me/BotFather): `/newbot`, задайте
   имя и username.
2. Скопируйте токен и добавьте в `.env`:

```dotenv
TELEGRAM_BOT_TOKEN=123456789:AAH...ваш-токен
# Username без @ — из него строится deep-link t.me/<username>?start=...
TELEGRAM_BOT_USERNAME=ujevidel_bot
# Сколько живёт одноразовая ссылка привязки.
TELEGRAM_LINK_TTL_MINUTES=15
# Обычно менять не нужно; отдельная настройка удобна для тестов/прокси.
TELEGRAM_API_BASE=https://api.telegram.org
# Если DNS отдаёт заблокированный IP, можно закрепить рабочий.
TELEGRAM_API_IP=
# Если api.telegram.org недоступен напрямую (регион/фаервол).
# Пример: http://user:pass@host:3128 или socks5://host:1080.
TELEGRAM_PROXY=
```

Проверить токен и узнать username можно запросом `getMe`:

```powershell
cd backend
$env:PYTHONPATH='.'
@'
import httpx
from app.config import settings
from scripts.telegram_bot import install_dns_override

install_dns_override()
token = settings.telegram_bot_token.strip()
res = httpx.get(
    f"{settings.telegram_api_base}/bot{token}/getMe",
    timeout=20,
)
print(res.json())
'@ | .\.venv\Scripts\python.exe -
```

3. Запустите бота отдельно от API:

```powershell
cd backend
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m scripts.telegram_bot
```

Если `TELEGRAM_BOT_TOKEN` пуст, бот выключен: скрипт завершается с кодом 1,
а `POST /api/telegram/link` отвечает `503`. `GET /api/telegram/status` при
этом продолжает работать и возвращает `configured: false`.

## 3. Привязка аккаунта

Telegram нельзя привязать «по номеру телефона» или паролю: это позволило бы
угнать аккаунт. Вместо этого используется одноразовая deep-link ссылка.

```text
Профиль на сайте
      │  POST /api/telegram/link
      ▼
Сервер создаёт random token (32 байта)
хранит SHA-256(token), TTL 15 минут
гасит предыдущие неиспользованные ссылки
      │
      ▼
t.me/<bot>?start=<token>
      │  пользователь нажимает Start
      ▼
Telegram → бот: /start <token>
      │
      ▼
consume_link_token: FOR UPDATE по token_hash
проверки: существует / не истёк / не использован / нет конфликта
      │
      ▼
users.telegram_id = <chat user id>
users.telegram_username = <@username>
token.used_at = now
```

Особенности:

- **Одноразовость.** Повторный `/start` тем же Telegram возвращает
  «уже привязан», а не ошибку: Telegram может повторить update после
  перезапуска бота.
- **Чужой Telegram.** Если `telegram_id` уже привязан к другому аккаунту,
  возвращается конфликт. Сначала нужно отвязать его в том аккаунте.
- **Новая ссылка гасит старую.** У пользователя не может быть двух активных
  ссылок одновременно.
- **TTL.** По умолчанию 15 минут; настраивается
  `TELEGRAM_LINK_TTL_MINUTES`.

## 4. Команды

| Команда | Доступ | Что делает |
|---|---|---|
| `/start [token]` | бесплатно | приветствие или привязка по токену |
| `/help` | бесплатно | список команд |
| `/status` | нужна привязка | подписка, остаток, число оценок и уведомления |
| `/random` | нужна привязка | случайный непросмотренный фильм |
| `/recommend [вайб]` | привязка + активная подписка | персональная подборка из 5 фильмов |
| `/unlink` | нужна привязка | отвязать Telegram |

`/recommend` принимает свободный текст после команды:

```text
/recommend мрачный осенний детектив
```

Вайб передаётся в тот же `recommend_for_user`, что и в API, поэтому
результаты совпадают с сайтом. Первый вызов может быть медленным: процесс
бота лениво загружает torch и чекпоинты модели.

Премиум-гейт повторяет API: без активной подписки `/recommend` отвечает
сообщением с просьбой активировать код в профиле. `/random`, `/status` и
`/help` остаются бесплатными, чтобы бот не был бесполезен без подписки.

Уведомления не включаются самим фактом привязки: это отдельное согласие.
Переключатель находится в профиле на сайте. Отвязка Telegram автоматически
выключает уведомления.

## 5. Модель данных

### `users`

| Поле | Смысл |
|---|---|
| `telegram_id` | числовой id пользователя Telegram, `BIGINT UNIQUE`, `NULL` — не привязан |
| `telegram_username` | `@username` на момент привязки, может отсутствовать |
| `telegram_notifications` | явное согласие на уведомления, `BOOLEAN NOT NULL DEFAULT FALSE` |

### `notification_logs`

| Поле | Смысл |
|---|---|
| `id` | PK |
| `user_id` | FK на `users`, `ON DELETE CASCADE` |
| `kind` | `pair_joined`, `pair_match`, `referral_bonus`, `subscription_expiry` |
| `dedupe_key` | стабильный ключ события, `UNIQUE`; защищает от дублей |
| `created_at` | когда создан claim перед отправкой |
| `sent_at` | когда сообщение успешно ушло; `NULL` — отправка не завершилась |

Запись создаётся **до** вызова Telegram. Если сеть или Bot API вернули ошибку,
claim удаляется, чтобы событие можно было обработать повторно. Записи без
`sent_at` старше часа считаются зависшими и переиспользуются.

### `telegram_link_tokens`

| Поле | Смысл |
|---|---|
| `id` | PK |
| `token_hash` | SHA-256 от токена, `UNIQUE`; plaintext не хранится |
| `user_id` | FK на `users`, `ON DELETE CASCADE` |
| `expires_at` | конец TTL |
| `used_at` | когда токен погашен; `NULL` — активен |
| `created_at` | когда создан |

Токен живёт только в ответе `POST /api/telegram/link` и в deep-link. В БД,
логах и админке его нет.

## 6. API

### `GET /api/telegram/status`

Требует пользовательский JWT.

```json
{
  "configured": true,
  "linked": true,
  "telegram_id": 123456789,
  "telegram_username": "durov",
  "notifications_enabled": true
}
```

`configured` показывает, заданы ли на сервере токен и username бота.
`notifications_enabled` — явное согласие пользователя на уведомления.

### `PATCH /api/telegram/settings`

Включает или выключает уведомления. Требует JWT.

```json
{
  "notifications_enabled": true
}
```

Ответ — тот же объект, что у `GET /api/telegram/status`. Включить уведомления
без привязки нельзя: сервер вернёт `409`. Выключить можно всегда. При
`DELETE /api/telegram/link` флаг сбрасывается в `false`.

### `POST /api/telegram/link`

Создаёт новую одноразовую ссылку. Требует JWT.

```json
{
  "deep_link": "https://t.me/ujevidel_bot?start=J8x...",
  "token": "J8x...",
  "expires_at": "2026-12-02T18:15:00+00:00",
  "bot_username": "ujevidel_bot"
}
```

Ошибки:

- `503` — бот не настроен (`TELEGRAM_BOT_TOKEN` или username пуст);
- `401` — нет/истёк JWT.

### `DELETE /api/telegram/link`

Отвязывает Telegram и возвращает новый статус. Бот сразу перестаёт узнавать
этот чат: поиск идёт по `users.telegram_id`.

## 7. Уведомления

### Какие события отправляются

| Событие | Кому | Когда |
|---|---|---|
| `pair_joined` | второму участнику пары | партнёр присоединился по ссылке |
| `pair_match` | обоим участникам | оба лайкнули один и тот же фильм |
| `referral_bonus` | пригласившему и приглашённому | после первой платной активации |
| `subscription_expiry` | владельцу подписки | осталось не больше 3 дней |

Уведомления отправляются только если одновременно выполнено три условия:

1. бот настроен (`TELEGRAM_BOT_TOKEN` и username);
2. у пользователя есть `telegram_id`;
3. пользователь включил `telegram_notifications` в профиле.

### Как работает дедупликация

У каждого события есть стабильный `dedupe_key`:

```text
pair_joined:{pair_id}:{new_member_id}:{member_id}
pair_match:{pair_id}:{movie_id}:{member_id}
referral_bonus:{referral_id}:{user_id}
subscription_expiry:{user_id}:{unix_timestamp_until}
```

Перед отправкой сервис делает `INSERT ... ON CONFLICT DO NOTHING` в
`notification_logs`. Если ключ уже есть, сообщение не дублируется. Это
защищает от повторного голосования за тот же фильм, повторной активации и
часовых прогонов фоновой задачи.

Если Telegram недоступен, запись удаляется, а ошибка логируется без токена
бота. Для напоминаний об окончании подписки следующий часовой прогон
попробует снова. Событийные уведомления (пара, реферал) не блокируют основной
запрос: они выполняются как background task после коммита.

### Фоновая проверка подписок

Polling-процесс при старте запускает `_expiry_loop`. Она сразу и затем раз в
час (`EXPIRY_CHECK_INTERVAL = 3600`) выбирает пользователей, у которых:

- подписка ещё активна;
- до конца осталось не больше трёх дней;
- Telegram привязан и уведомления включены.

Повторный запуск не дублирует сообщение благодаря ключу с датой окончания.
После продления подписки появляется новый `subscription_until`, а значит и
новый ключ для будущего напоминания.

### Ограничения доставки

- Telegram не гарантирует доставку: пользователь мог заблокировать бота.
- Нет отдельной очереди и бесконечных ретраев. Ошибка не ломает активацию,
  мэтч или голосование, но событийное сообщение может не дойти.
- Текст экранируется через `html.escape`, чтобы имена и названия фильмов не
  ломали HTML-разметку Telegram.
- Таймаут отправки — 8 секунд, чтобы недоступный Bot API не держал запрос
  пользователя.

## 8. Безопасность

- **32 байта энтропии** (`secrets.token_urlsafe`) — перебор ссылки
  нереалистичен.
- **Одноразовость и TTL** ограничивают ущерб от утечки ссылки из чата.
- **SHA-256 в БД**: дамп базы не позволяет воспользоваться токеном.
- **`telegram_id UNIQUE`**: один Telegram не может обслуживать два аккаунта.
- **Токен бота — секрет.** Если он утёк, злоумышленник управляет ботом.
  Перевыпустите токен в BotFather и обновите `.env`.
- **Бот не доверяет тексту из чата.** Команды разбираются явно; никакой
  пользовательский текст не подставляется в SQL.
- **HTML экранируется** перед отправкой (`html.escape`), чтобы название
  фильма или вайб не ломали разметку Telegram.

## 9. Запуск в проде

### Если `api.telegram.org` недоступен

В некоторых сетях и регионах Telegram Bot API блокируется: `getUpdates` и
`sendMessage` падают с `ConnectTimeout`. Есть три рабочих варианта.

**1. Закрепить рабочий IP (без прав администратора).** Часто DNS отдаёт
заблокированный адрес, хотя другие IP Telegram доступны. Проверьте:

```powershell
# Какой IP отдаёт DNS
Resolve-DnsName api.telegram.org

# Проверьте несколько известных IP
Test-NetConnection 149.154.167.220 -Port 443
```

Если какой-то IP открыт, задайте его:

```dotenv
TELEGRAM_API_IP=149.154.167.220
```

Бот подменит разрешение имени только в своём процессе: TLS-сертификат и SNI
остаются настоящими, hosts-файл и права администратора не нужны. IP может
измениться — тогда найдите новый тем же способом.

**2. Прокси.** Если доступен HTTP/SOCKS-прокси:

```dotenv
TELEGRAM_PROXY=http://user:pass@proxy-host:3128
# или
TELEGRAM_PROXY=socks5://proxy-host:1080
```

Для SOCKS-прокси установите `pip install "httpx[socks]"`.

**3. Другой сервер.** Запустите бота на VPS, где `api.telegram.org:443`
доступен, и разрешите ему подключение к PostgreSQL. API и фронтенд можно
оставить на текущем сервере.

Проверка доступности:

```powershell
Test-NetConnection api.telegram.org -Port 443
```

Бот — долгоживущий процесс. Держите **ровно один** экземпляр на один токен:
при двух polling-процессах Telegram отвечает `409 Conflict`.

### systemd

```ini
[Unit]
Description=UzheVidel Telegram bot
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
WorkingDirectory=/opt/ujevidel/backend
Environment=PYTHONPATH=.
ExecStart=/opt/ujevidel/backend/.venv/bin/python -m scripts.telegram_bot
Restart=always
RestartSec=5
User=ujevidel

[Install]
WantedBy=multi-user.target
```

### Windows

Подойдёт Task Scheduler с триггером «At startup» или NSSM. Команда:

```powershell
cd E:\PycharmProjects\ужевидел\backend
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m scripts.telegram_bot
```

### Docker Compose

Добавьте сервис с тем же образом/окружением, что и backend, и командой
`python -m scripts.telegram_bot`. Не масштабируйте его через `replicas > 1`.

При старте скрипт вызывает `deleteWebhook`: polling и webhook
взаимоисключающи. Если webhook был настроен раньше, он снимается.

В том же процессе запускается фоновая проверка подписок: сразу после старта и
затем раз в час. Она отправляет напоминания только привязанным пользователям
с включёнными уведомлениями и не требует отдельного cron.

Смещение `update_id` хранится в памяти. После рестарта Telegram может
повторно прислать последний update — одноразовый токен и проверка
`already_linked` делают это безопасным.

## 10. Ограничения

- Нет webhook-режима и горизонтального масштабирования polling.
- Уведомления идут только в Telegram; email и push не поддерживаются.
- Нет отдельной очереди и гарантированной доставки: при недоступном Bot API
  событийное сообщение может потеряться. Напоминание о подписке повторится
  на следующем часовом прогоне.
- `TELEGRAM_BOT_USERNAME` обязателен: без него нельзя построить deep-link,
  поэтому бот считается выключенным.
- `/recommend` синхронно считает рекомендации в процессе бота; при большой
  нагрузке стоит вынести ML в отдельный воркер.
- Бот и API должны смотреть в одну БД, иначе привязка и уведомления не увидят
  пользователя.

## 11. Тесты

В `backend/tests/test_api_and_ml.py`:

- `test_telegram_link_flow` — статус, создание ссылки, хеш в БД, привязка,
  настройки уведомлений, повторный `/start`, отвязка;
- `test_telegram_link_token_expiry_and_conflict` — истёкший токен, конфликт
  `telegram_id`, неизвестный токен;
- `test_telegram_disabled_without_token` — `configured: false` и `503` без
  токена;
- `test_telegram_notification_dedupe_and_failure_retry` — согласие, уникальный
  `dedupe_key`, удаление claim при ошибке и повторная отправка;
- `test_pair_notifications_on_join_and_match` — уведомление партнёру о входе
  в пару и обоим участникам о мэтче без дублей;
- `test_referral_bonus_sends_telegram_notifications` — два сообщения после
  первой платной активации приглашённого;
- `test_subscription_expiry_notification_job` — окно 3 дней и идемпотентность
  часового прогона.

Запуск:

```powershell
cd backend
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q -k telegram
```

Тесты подменяют `settings.telegram_bot_token` и
`settings.telegram_bot_username` и восстанавливают их в `finally`, поэтому
не зависят от `.env`.

## 12. Файлы

- `backend/app/telegram.py` — сервис токенов и привязки;
- `backend/app/telegram_api.py` — общий клиент Bot API, DNS-обход и redaction;
- `backend/app/notifications.py` — уведомления, dedupe и тексты сообщений;
- `backend/app/routers/telegram.py` — HTTP API, включая настройки;
- `backend/scripts/telegram_bot.py` — polling-процесс, команды и часовая
  проверка окончания подписок;
- `backend/app/models.py` — `TelegramLinkToken`, `NotificationLog`, поля `User`;
- `backend/app/schemas.py` — `TelegramStatusOut`, `TelegramSettingsRequest`,
  `TelegramLinkOut`;
- `frontend/src/pages/ProfilePage.tsx` — карточка привязки и переключатель
  уведомлений в профиле.
