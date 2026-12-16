# Экзаменационные задания

## Что настроено

Папки соответствуют заданиям A, B и C в All Cups.

| Папка | CUPS task | Рабочая область |
| --- | ---: | --- |
| `task-1` (A) | `3778` | `/project_seminar_exam/1985/3778` |
| `task-2` (B) | `3779` | `/project_seminar_exam/1985/3779` |
| `task-3` (C) | `3780` | `/project_seminar_exam/1985/3780` |

Общий загрузчик `scripts/upload.py` повторяет запросы браузера:

1. получает временную ссылку через `generate_link`;
2. загружает CSV методом `PUT`;
3. подтверждает загрузку через `upload_solution`, передавая `solution_link_id`, `ml_file_format=1` и `comment`;
4. ждёт числовой public/private score в `uploaded_solutions`;
5. получает место и общий коэффициент из общей таблицы;
6. получает место и коэффициент участника в таблице задания через `task/{task_id}/leaderboard`;
7. отправляет сводку в Telegram и сохраняет JSON-результат как GitHub artifact.

Параметры экзамена лежат в `cups.json`, параметры заданий — в `task-N/task.json`.

## Структура задания

```text
task-N/
├── src/                         # основной код
├── notebooks/                   # эксперименты
├── submissions/
│   ├── current/submission.csv   # актуальный файл, запускает Action
│   └── archive/                 # важные прошлые версии
├── README.md
└── task.json
```

## Подключение Telegram-бота

1. Откройте `@BotFather`, выполните `/newbot` и сохраните выданный token.
2. Для личных уведомлений напишите новому боту `/start`. Для группы добавьте бота в группу и отправьте там команду `/start@имя_бота`.
3. Откройте в браузере `https://api.telegram.org/bot<TOKEN>/getUpdates` и найдите `message.chat.id`. У группы ID обычно отрицательный.
4. Если используется отдельная тема forum-группы, возьмите `message_thread_id` из того же ответа.

## Настройка GitHub Actions

Откройте репозиторий → **Settings → Secrets and variables → Actions → Secrets → New repository secret** и добавьте:

| Secret | Что положить |
| --- | --- |
| `CUPS_COOKIE` | целиком значение заголовка `Cookie` из авторизованного запроса к `cups.online` |
| `CUPS_CSRF` | значение заголовка `X-CSRFToken` из POST `upload_solution` |
| `TELEGRAM_BOT_TOKEN` | token от BotFather |
| `TELEGRAM_CHAT_ID` | найденный `message.chat.id` |
| `TELEGRAM_THREAD_ID` | необязательно, ID темы Telegram |

Cookie не попал в экспортированные HAR: массив `cookies` пуст и заголовок `Cookie` отсутствует. Его нужно взять в DevTools браузера: **Network → любой запрос к cups.online → Request Headers → Cookie**. При истечении сессии обновите `CUPS_COOKIE` и `CUPS_CSRF` в Secrets.

Для локального запуска можно создать игнорируемый git-файл `.secrets/cups.env`:

```text
COOKIE='...'
CSRF='...'
```

## Работа команды

1. Пишите код в `src/` и `notebooks/`.
2. Важные прошлые CSV складывайте в `submissions/archive/`.
3. Новый файл сохраняйте строго как `submissions/current/submission.csv`.
4. После push/merge в `main` workflow отправит только изменённое задание. Несколько CSV в одном коммите обрабатываются отдельными jobs.
5. Ручной повторный запуск: **Actions → Submit exam solution → Run workflow**.

Бот сообщит коэффициент нового решения, место и коэффициент в таблице задания, а также место и коэффициент в общем зачёте.

