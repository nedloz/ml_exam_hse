from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import upload


class UploadTests(unittest.TestCase):
    def test_validate_csv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "submission.csv"
            path.write_text("id,prediction\n1,0.1\n2,0.2\n", encoding="utf-8")
            self.assertEqual(upload.validate_csv(path), (2, 2))

    def test_submission_score_waits_for_numeric_value(self) -> None:
        self.assertIsNone(upload.submission_score({"score": {"public": None, "private": None}}))
        self.assertEqual(upload.submission_score({"score": {"public": 0.8455}}), 0.8455)
        self.assertEqual(upload.submission_score({"complete_score": 1.0}), 1.0)

    def test_upload_matches_har_multipart_fields(self) -> None:
        response = Mock()
        response.json.return_value = {"data": {"url": "https://storage.example/file", "file_link_id": 42}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "submission.csv"
            path.write_text("id,prediction\n1,0.1\n", encoding="utf-8")
            with (
                patch.object(upload.requests, "get", return_value=response),
                patch.object(upload.requests, "put", return_value=response),
                patch.object(upload.requests, "post", return_value=response) as post,
            ):
                upload.upload(path, "comment", 3779, "https://cups.online/task/3779", "cookie", "csrf")
        files = post.call_args.kwargs["files"]
        self.assertEqual(files["solution_link_id"], (None, "42"))
        self.assertEqual(files["ml_file_format"], (None, "1"))
        self.assertEqual(files["comment"], (None, "comment"))

    def test_ranking_uses_user_id_across_task_leaderboard_pages(self) -> None:
        leaderboard = {
            "totals": 22,
            "next": None,
            "results": [
                {"user": {"id": 1219013}, "rank": 12, "score": 2.6849},
            ],
        }
        next_page = f"{upload.BASE}/api_v2/task/3779/leaderboard/?page=2"
        task_first_page = {
            "totals": 20,
            "next": next_page,
            "results": [{"user": {"id": 42}, "rank": 1, "score": 0.8455}],
        }
        task_second_page = {
            "totals": 20,
            "next": None,
            "results": [{"user": {"id": 1219013}, "rank": 6, "score": 0.8455}],
        }
        responses = [leaderboard, [{"score": 0.8455}], task_first_page, task_second_page]
        with patch.object(upload, "get_json", side_effect=responses) as get_json:
            result = upload.get_ranking(
                {"contest_slug": "project_seminar_exam", "round_id": 1985, "user_id": 1219013},
                3779,
                {},
            )
        self.assertEqual(result["rank"], 12)
        self.assertEqual(result["participants"], 22)
        self.assertEqual(result["task_score"], 0.8455)
        self.assertEqual(result["task_rank"], 6)
        self.assertEqual(result["task_participants"], 20)
        self.assertEqual(get_json.call_args_list[3].args[0], next_page)

    def test_anonymous_table_uses_only_unambiguous_scores(self) -> None:
        rows = [{"rank": 6, "score": 0.85, "user": {"login": None}}]
        payload = {"totals": 20, "results": rows}
        url = f"{upload.BASE}/api_v2/task/3779/leaderboard/"
        with patch.object(upload, "get_json", return_value=payload):
            row, _ = upload.find_leaderboard_row(url, {}, 42, {}, task_score=0.85)
            self.assertEqual(row["rank"], 6)
            rows.append({"rank": 7, "score": 0.85})
            row, _ = upload.find_leaderboard_row(url, {}, 42, {}, task_score=0.85)
            self.assertEqual(row, {})

    def test_task_mapping_matches_cups_task_order(self) -> None:
        expected = {"task-1": 3778, "task-2": 3779, "task-3": 3780}
        for task, task_id in expected.items():
            config = json.loads(
                (upload.ROOT / "exam" / task / "task.json").read_text(encoding="utf-8")
            )
            self.assertEqual(config["task_id"], task_id)
            self.assertTrue(config["task_url"].endswith(f"/{task_id}"))

    def test_telegram_message_contains_ranking_and_scores(self) -> None:
        text = upload.telegram_text(
            "Задание 1",
            {"submission_score": 0.84, "state": "checked"},
            {
                "rank": 12, "participants": 22, "total_score": 2.68,
                "task_score": 0.85, "task_rank": 6, "task_participants": 20,
            },
            None,
        )
        self.assertIn("12 из 22", text)
        self.assertIn("6 из 20", text)
        self.assertIn("0.84", text)
        self.assertIn("2.68", text)


if __name__ == "__main__":
    unittest.main()

