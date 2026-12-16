#!/usr/bin/env python3
"""Find task submissions changed by a push and expose them as a JSON matrix."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess


TASK_RE = re.compile(
    r"^exam/(task-[123])/submissions/current/submission\.csv$"
)
ALL_TASKS = ("task-1", "task-2", "task-3")
ZERO_SHA = "0" * 40


def changed_files(before: str, sha: str) -> list[str]:
    if not sha:
        raise ValueError("Current commit SHA is empty")

    if not before or before == ZERO_SHA:
        command = [
            "git",
            "diff-tree",
            "--root",
            "--no-commit-id",
            "--name-only",
            "-r",
            sha,
        ]
    else:
        command = ["git", "diff", "--name-only", before, sha]

    completed = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return [line.strip().replace("\\", "/") for line in completed.stdout.splitlines()]


def tasks_from_paths(paths: list[str]) -> list[str]:
    return sorted(
        {
            match.group(1)
            for path in paths
            if (match := TASK_RE.fullmatch(path)) is not None
        }
    )


def write_output(tasks: list[str]) -> None:
    value = json.dumps(tasks, separators=(",", ":"))
    output_path = os.getenv("GITHUB_OUTPUT")
    if output_path:
        with Path(output_path).open("a", encoding="utf-8") as output:
            output.write(f"tasks={value}\n")
    print(value)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--event", choices=("push", "workflow_dispatch"), required=True)
    parser.add_argument("--before", default="")
    parser.add_argument("--sha", default="")
    parser.add_argument("--manual", choices=("all", "task-1", "task-2", "task-3"), default="all")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.event == "workflow_dispatch":
        if args.manual == "all":
            repo_root = Path(__file__).resolve().parents[2]
            tasks = [
                task
                for task in ALL_TASKS
                if (repo_root / "exam" / task / "submissions" / "current" / "submission.csv").is_file()
            ]
        else:
            tasks = [args.manual]
    else:
        tasks = tasks_from_paths(changed_files(args.before, args.sha))
    write_output(tasks)


if __name__ == "__main__":
    main()

