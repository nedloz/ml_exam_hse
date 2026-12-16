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

    def test_ranking_uses_user_id_and_task_result(self) -> None:
        leaderboard = {
            "totals": 22,
            "next": None,
            "results": [
                {"user": {"id": 1219013}, "rank": 12, "score": 2.6849},
            ],
        }
        task_results = [{"score": 0.8455}]
        with patch.object(upload, "get_json", side_effect=[leaderboard, task_results]) as get_json:
            result = upload.get_ranking(
                {"contest_slug": "project_seminar_exam", "round_id": 1985, "user_id": 1219013},
                3779,
                {},
            )
        self.assertEqual(result["rank"], 12)
        self.assertEqual(result["participants"], 22)
        self.assertEqual(result["task_score"], 0.8455)
        self.assertEqual(get_json.call_args_list[1].kwargs["params"]["user_id"], 1219013)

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
            {"rank": 12, "participants": 22, "total_score": 2.68, "task_score": 0.85},
            None,
        )
        self.assertIn("12 из 22", text)
        self.assertIn("0.84", text)
        self.assertIn("2.68", text)


if __name__ == "__main__":
    unittest.main()

