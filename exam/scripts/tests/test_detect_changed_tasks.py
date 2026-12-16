from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from detect_changed_tasks import tasks_from_paths


class DetectChangedTasksTests(unittest.TestCase):
    def test_detects_only_current_submission_files(self) -> None:
        paths = [
            "exam/task-2/submissions/current/submission.csv",
            "exam/task-1/submissions/current/submission.csv",
            "exam/task-1/src/train.py",
            "exam/task-3/submissions/archive/old.csv",
        ]
        self.assertEqual(tasks_from_paths(paths), ["task-1", "task-2"])

    def test_rejects_unknown_task_and_wrong_filename(self) -> None:
        paths = [
            "exam/task-4/submissions/current/submission.csv",
            "exam/task-1/submissions/current/other.csv",
        ]
        self.assertEqual(tasks_from_paths(paths), [])


if __name__ == "__main__":
    unittest.main()

