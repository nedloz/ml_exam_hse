# Экзаменационные задания

Для каждого задания подготовлен одинаковый каркас:

```text
task-N/
├── src/                         # основной код
├── notebooks/                   # эксперименты
├── submissions/
│   ├── current/submission.csv   # актуальный файл, запускает Action
│   └── archive/                 # важные прошлые версии
├── README.md
└── task.json                    # пустые task_id и task_url до получения роутов
```

Общий `scripts/upload.py` повторяет cookie-based загрузку из остальных работ: `generate_link`, загрузка CSV по выданной ссылке, `upload_solution` с CSRF и опрос статуса.

Пока роуты не предоставлены, `task_id` и `task_url` намеренно оставлены пустыми. Позже их можно записать в `task-N/task.json` или в GitHub repository variables `TASK_N_ID` и `TASK_N_URL`. Разбор места в таблице также добавляется после получения формата ответа таблицы.

GitHub Secrets, которые будет использовать workflow:

- `CUPS_COOKIE`
- `CUPS_CSRF`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAM_THREAD_ID` — необязательно, только для темы Telegram-группы

Рабочий порядок: писать код в `src/`/`notebooks/`, сохранять важные старые CSV в `submissions/archive/`, а новый файл класть строго в `submissions/current/submission.csv`. После попадания этого файла в `main` workflow обработает изменённое задание.

