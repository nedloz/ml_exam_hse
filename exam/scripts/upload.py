#!/usr/bin/env python3
"""Upload a submission to CUPS with cookies and notify Telegram."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

import requests


ROOT = Path(__file__).resolve().parents[2]
TASKS = {"task-1", "task-2", "task-3"}
BASE = "https://cups.online"
DEFAULT_TIMEOUT = 30


class UploadError(RuntimeError):
    pass


def task_prefix(task: str) -> str:
    return task.upper().replace("-", "_")


def load_config(task: str) -> dict[str, Any]:
    path = ROOT / "exam" / task / "task.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise UploadError(f"Не удалось прочитать {path.relative_to(ROOT)}: {error}") from error
    if not isinstance(config, dict):
        raise UploadError("task.json должен содержать JSON-объект")
    return config


def load_exam_config() -> dict[str, Any]:
    path = ROOT / "exam" / "cups.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise UploadError(f"Не удалось прочитать {path.relative_to(ROOT)}: {error}") from error
    if not isinstance(config, dict):
        raise UploadError("cups.json должен содержать JSON-объект")
    return config


def submission_path(task: str) -> Path:
    return ROOT / "exam" / task / "submissions" / "current" / "submission.csv"


def validate_csv(path: Path) -> tuple[int, int]:
    if not path.is_file():
        raise UploadError(f"Нет файла {path.relative_to(ROOT)}")
    if path.stat().st_size == 0:
        raise UploadError("submission.csv пуст")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.reader(source)
            header = next(reader, None)
            if not header or not any(cell.strip() for cell in header):
                raise UploadError("В submission.csv нет заголовка")
            width = len(header)
            rows = 0
            for line_number, row in enumerate(reader, start=2):
                if not row or not any(cell.strip() for cell in row):
                    continue
                if len(row) != width:
                    raise UploadError(
                        f"Строка {line_number}: {len(row)} столбцов вместо {width}"
                    )
                rows += 1
    except UnicodeDecodeError as error:
        raise UploadError("submission.csv должен быть в UTF-8") from error
    except csv.Error as error:
        raise UploadError(f"Некорректный CSV: {error}") from error
    if rows == 0:
        raise UploadError("В submission.csv нет строк с данными")
    return width, rows


def load_cups_secrets() -> tuple[str, str]:
    cookie = os.getenv("CUPS_COOKIE", "").strip()
    csrf = os.getenv("CUPS_CSRF", "").strip()
    local_file = ROOT / ".secrets" / "cups.env"
    if (not cookie or not csrf) and local_file.is_file():
        values = dict(
            re.findall(r"^(\w+)='(.*)'$", local_file.read_text(encoding="utf-8"), re.M)
        )
        cookie = values.get("COOKIE", "")
        csrf = values.get("CSRF", "")
    if not cookie or not csrf:
        raise UploadError("Не заданы CUPS_COOKIE и CUPS_CSRF")
    cookie = cookie.strip()
    if cookie.lower().startswith("cookie:"):
        cookie = cookie.split(":", 1)[1].strip()
    if len(cookie) >= 2 and cookie[0] == cookie[-1] and cookie[0] in {"'", '"'}:
        cookie = cookie[1:-1].strip()
    if "\n" in cookie or "\r" in cookie:
        raise UploadError("CUPS_COOKIE должен быть одной строкой без переносов")

    if not cookie or "=" not in cookie:
        raise UploadError("CUPS_COOKIE должен содержать значение заголовка Cookie")
    if "\n" in csrf or "\r" in csrf:
        raise UploadError("CUPS_CSRF должен быть одной строкой без переносов")
    return cookie, csrf


def task_settings(task: str, config: dict[str, Any]) -> tuple[int, str]:
    prefix = task_prefix(task)
    raw_id = os.getenv(f"{prefix}_ID", "").strip() or config.get("task_id")
    task_url = os.getenv(f"{prefix}_URL", "").strip() or str(config.get("task_url", "")).strip()
    if not raw_id and task_url:
        match = re.search(r"/(\d+)/?$", task_url)
        raw_id = match.group(1) if match else None
    try:
        task_id = int(raw_id)
    except (TypeError, ValueError) as error:
        raise UploadError(
            f"Для {task} задайте task_id в task.json или GitHub variable {prefix}_ID"
        ) from error
    if not task_url.startswith(f"{BASE}/"):
        raise UploadError(
            f"Для {task} задайте полную ссылку CUPS в task.json или GitHub variable {prefix}_URL"
        )
    return task_id, task_url


def cups_headers(cookie: str, task_url: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "X-Requested-With": "XMLHttpRequest",
        "Referer": task_url,
    }


def response_error(error: requests.RequestException, stage: str = "запрос") -> UploadError:
    response = error.response
    if response is None:
        return UploadError(f"Ошибка запроса на этапе {stage} ({type(error).__name__})")
    hint = ""
    if response.status_code == 403 and stage == "upload_solution":
        hint = ". Проверьте Cookie и X-CSRFToken из одного свежего запроса CUPS"
    elif response.status_code == 403 and stage in {"generate_link", "uploaded_solutions"}:
        hint = ". Проверьте актуальность CUPS_COOKIE и доступ аккаунта к заданию"
    return UploadError(f"HTTP {response.status_code} на этапе {stage}{hint}")


def status(task_id: int, headers: dict[str, str]) -> list[dict[str, Any]]:
    try:
        response = requests.get(
            f"{BASE}/api_v2/task/{task_id}/uploaded_solutions/",
            params={"page_size": 100},
            headers=headers,
            timeout=DEFAULT_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as error:
        if isinstance(error, requests.RequestException):
            raise response_error(error, "uploaded_solutions") from error
        raise UploadError("CUPS вернул некорректный JSON со статусом") from error
    results = payload.get("results", [])
    if not isinstance(results, list):
        raise UploadError("В ответе CUPS нет списка results")
    return [row for row in results if isinstance(row, dict)]


def upload(
    path: Path,
    comment: str,
    task_id: int,
    task_url: str,
    cookie: str,
    csrf: str,
) -> None:
    headers = cups_headers(cookie, task_url)
    stage = "generate_link"
    try:
        response = requests.get(
            f"{BASE}/api_v2/task/{task_id}/upload_solution/generate_link/",
            params={"filename": path.name, "is_sandbox": 0},
            headers=headers,
            timeout=DEFAULT_TIMEOUT,
        )
        response.raise_for_status()
        link = response.json()["data"]

        stage = "PUT временной ссылки"
        response = requests.put(
            link["url"],
            data=path.read_bytes(),
            headers={"Content-Type": "text/csv"},
            timeout=60,
        )
        response.raise_for_status()

        stage = "upload_solution"
        response = requests.post(
            f"{BASE}/api_v2/task/{task_id}/upload_solution/",
            headers={**headers, "X-CSRFToken": csrf, "Origin": BASE},
            files={
                "solution_link_id": (None, str(link["file_link_id"])),
                "ml_file_format": (None, "1"),
                "comment": (None, comment),
            },
            timeout=DEFAULT_TIMEOUT,
        )
        response.raise_for_status()
    except (requests.RequestException, ValueError, KeyError) as error:
        if isinstance(error, requests.RequestException):
            raise response_error(error, stage) from error
        raise UploadError("CUPS вернул неожиданный ответ при загрузке") from error


def numeric_score(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    return None


def submission_score(row: dict[str, Any]) -> float | int | None:
    score = row.get("score")
    if isinstance(score, dict):
        for key in ("public", "private"):
            value = numeric_score(score.get(key))
            if value is not None:
                return value
    value = numeric_score(score)
    if value is not None:
        return value
    return numeric_score(row.get("complete_score"))


def wait_for_result(
    task_id: int,
    headers: dict[str, str],
    comment: str,
    attempts: int,
    interval: float,
) -> dict[str, Any]:
    last_row: dict[str, Any] | None = None
    failed_states = {"failed", "error", "rejected"}
    for attempt in range(1, attempts + 1):
        if attempt > 1:
            time.sleep(interval)
        rows = status(task_id, headers)
        row = next((item for item in rows if item.get("comment") == comment), None)
        if row is None:
            print(f"Решение пока не появилось ({attempt}/{attempts})")
            continue
        last_row = row
        state = str(row.get("state", "")).lower()
        if state in failed_states:
            raise UploadError(f"Проверка CUPS завершилась со статусом {state}")
        if row.get("error_message"):
            raise UploadError(f"Ошибка проверки CUPS: {row['error_message']}")
        score = submission_score(row)
        if score is not None:
            row["submission_score"] = score
            return row
        print(f"Проверка ещё идёт ({attempt}/{attempts}, state={state or 'unknown'})")
    if last_row is not None:
        raise UploadError(f"Не дождались score, последний state={last_row.get('state')}")
    raise UploadError("Не нашли загруженное решение в списке CUPS")


def get_json(
    url: str,
    *,
    headers: dict[str, str],
    params: dict[str, Any] | None = None,
) -> Any:
    try:
        response = requests.get(url, params=params, headers=headers, timeout=DEFAULT_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as error:
        raise response_error(error, "получение рейтинга") from error
    except ValueError as error:
        raise UploadError("CUPS вернул некорректный JSON рейтинга") from error


def find_leaderboard_row(
    url: str,
    params: dict[str, Any],
    user_id: int,
    headers: dict[str, str],
    *,
    task_score: float | int | None = None,
    use_my_row: bool = False,
) -> tuple[dict[str, Any], int]:
    participants = 0
    score_rows: list[dict[str, Any]] = []
    visited = set()
    page: str | None = url
    query: dict[str, Any] | None = params
    while page:
        if page in visited or page.split("?", 1)[0] != url:
            raise UploadError("Некорректная ссылка на следующую страницу таблицы CUPS")
        visited.add(page)
        payload = get_json(page, headers=headers, params=query)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise UploadError("Неожиданный формат таблицы CUPS")
        participants = int(payload.get("totals") or participants)
        own_row = payload.get("my")
        if use_my_row and isinstance(own_row, dict) and own_row.get("rank") is not None:
            return own_row, participants
        for row in payload["results"]:
            if not isinstance(row, dict):
                continue
            if (row.get("user") or {}).get("id") == user_id:
                return row, participants
            if task_score is not None and numeric_score(row.get("score")) == task_score:
                score_rows.append(row)
        page = payload.get("next")
        query = None
    if score_rows and len({row.get("rank") for row in score_rows}) == 1:
        return score_rows[0], participants
    return {}, participants


def get_ranking(
    exam_config: dict[str, Any],
    task_id: int,
    headers: dict[str, str],
) -> dict[str, Any]:
    contest_slug = str(exam_config["contest_slug"])
    round_id = int(exam_config["round_id"])
    user_id = int(os.getenv("CUPS_USER_ID", "") or exam_config["user_id"])
    participant, participants = find_leaderboard_row(
        f"{BASE}/api_v2/contests/{contest_slug}/result/",
        {"round": round_id, "page_size": 100},
        user_id,
        headers,
    )
    if not participant:
        raise UploadError(f"Пользователь {user_id} не найден в таблице CUPS")

    task_results = get_json(
        f"{BASE}/api_v2/round/{round_id}/task_results/",
        headers=headers,
        params={"task_id": task_id, "user_id": user_id},
    )
    task_score = None
    if isinstance(task_results, list) and len(task_results) == 1:
        task_score = numeric_score(task_results[0].get("score"))
    task_row, task_participants = find_leaderboard_row(
        f"{BASE}/api_v2/task/{task_id}/leaderboard/",
        {"page_size": 100},
        user_id,
        headers,
        task_score=task_score,
        use_my_row=True,
    )
    return {
        "rank": participant.get("rank"),
        "participants": participants,
        "total_score": numeric_score(participant.get("score")),
        "task_score": task_score if task_score is not None else numeric_score(task_row.get("score")),
        "task_rank": task_row.get("rank"),
        "task_participants": task_participants,
    }


def format_metric(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return "—"
    if isinstance(value, (int, float)):
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value)


def format_place(rank: Any, participants: Any) -> str:
    place = format_metric(rank)
    return f"{place} из {participants}" if rank is not None and participants else place


def telegram_text(
    display_name: str,
    result: dict[str, Any] | None,
    ranking: dict[str, Any] | None,
    error: str | None,
) -> str:
    actor = os.getenv("GITHUB_ACTOR", "unknown")
    repository = os.getenv("GITHUB_REPOSITORY", "")
    sha = os.getenv("GITHUB_SHA", "")
    if error:
        lines = [
            "❌ <b>Ошибка отправки решения</b>",
            f"📌 {html.escape(display_name)}",
            f"⚠️ {html.escape(error)}",
        ]
    else:
        assert result is not None
        ranking = ranking or {}
        place = format_place(ranking.get("rank"), ranking.get("participants"))
        task_place = format_place(ranking.get("task_rank"), ranking.get("task_participants"))
        lines = [
            "✅ <b>Решение загружено в CUPS</b>",
            f"📌 {html.escape(display_name)}",
            f"🧪 Коэффициент решения: <b>{format_metric(result.get('submission_score'))}</b>",
            f"⭐ Коэффициент задания в таблице: <b>{format_metric(ranking.get('task_score'))}</b>",
            f"🏅 Место по заданию: <b>{html.escape(task_place)}</b>",
            f"🏆 Место в общем зачёте: <b>{html.escape(place)}</b>",
            f"📊 Общий коэффициент: <b>{format_metric(ranking.get('total_score'))}</b>",
            f"🔄 Статус: {html.escape(str(result.get('state', '—')))}",
        ]
    lines.append(f"👤 {html.escape(actor)}")
    if repository and sha:
        url = f"https://github.com/{repository}/commit/{sha}"
        lines.append(f'🔗 <a href="{html.escape(url, quote=True)}">Коммит</a>')
    return "\n".join(lines)


def notify_telegram(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise UploadError("Не заданы TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID")
    data = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    thread_id = os.getenv("TELEGRAM_THREAD_ID", "").strip()
    if thread_id:
        data["message_thread_id"] = thread_id
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=data,
            timeout=30,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        raise UploadError("Не удалось отправить сообщение в Telegram") from error


def write_receipt(
    path: Path,
    task: str,
    result: dict[str, Any],
    ranking: dict[str, Any],
) -> None:
    receipt = {
        "task": task,
        "id": result.get("id"),
        "state": result.get("state"),
        "submission_score": result.get("submission_score"),
        "task_score": ranking.get("task_score"),
        "task_rank": ranking.get("task_rank"),
        "task_participants": ranking.get("task_participants"),
        "rank": ranking.get("rank"),
        "participants": ranking.get("participants"),
        "total_score": ranking.get("total_score"),
        "commit": os.getenv("GITHUB_SHA") or None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def make_comment(task: str) -> str:
    actor = os.getenv("GITHUB_ACTOR", "local")
    sha = os.getenv("GITHUB_SHA", "manual")[:12]
    return f"github:{task}:{actor}:{sha}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", choices=sorted(TASKS), required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--receipt", type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    display_name = args.task
    try:
        config = load_config(args.task)
        exam_config = load_exam_config()
        display_name = str(config.get("display_name", args.task))
        path = submission_path(args.task)
        task_id, task_url = task_settings(args.task, config)
        if args.dry_run:
            columns, rows = validate_csv(path)
            print(f"OK: {display_name}, CUPS task {task_id}, {columns} столбцов, {rows} строк")
            return 0

        if not path.is_file():
            raise UploadError(f"Нет файла {path.relative_to(ROOT)}")
        cookie, csrf = load_cups_secrets()
        comment = make_comment(args.task)
        upload(path, comment, task_id, task_url, cookie, csrf)
        result = wait_for_result(
            task_id,
            cups_headers(cookie, task_url),
            comment,
            int(config.get("poll_attempts", 30)),
            float(config.get("poll_interval_seconds", 10)),
        )
        ranking_delay = float(exam_config.get("ranking_delay_seconds", 5))
        if ranking_delay > 0:
            time.sleep(ranking_delay)
        ranking = get_ranking(
            exam_config,
            task_id,
            cups_headers(cookie, task_url),
        )
        if args.receipt:
            write_receipt(args.receipt, args.task, result, ranking)
        notify_telegram(telegram_text(display_name, result, ranking, None))
        print(
            f"Готово: {display_name}, score={result.get('submission_score')}, "
            f"rank={ranking.get('rank')}"
        )
        return 0
    except UploadError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        if not args.dry_run:
            try:
                notify_telegram(telegram_text(display_name, None, None, str(error)))
            except UploadError as notify_error:
                print(f"ERROR: {notify_error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

