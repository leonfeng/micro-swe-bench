# task_loader.py
from __future__ import annotations

from pathlib import Path
import subprocess
from harness import EvalTask


import sys


def extract_task_from_commit(
    repo_path: Path,
    fix_commit: str,
    task_id: str,
    issue_description: str,
) -> EvalTask:
    """
    Given a bug-fix commit that contains both tests and code changes:
    - Sets base_commit to fix_commit~1 (the broken state).
    - Extracts only the test changes as `test_patch`.
    """
    base_commit = f"{fix_commit}~1"

    # 1. Extract diff for tests only
    diff_proc = subprocess.run(
        ["git", "diff", base_commit, fix_commit, "--", "tests/"],
        cwd=repo_path,
        capture_output=True,
        text=True,
        check=True,
    )
    test_patch = diff_proc.stdout

    if not test_patch.strip():
        raise ValueError(f"Commit {fix_commit} has no changes under tests/")

    # 2. Identify which test file was modified to keep pytest fast
    test_files = subprocess.run(
        ["git", "diff", "--name-only", base_commit, fix_commit, "--", "tests/"],
        cwd=repo_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    target_tests = [f for f in test_files if f.endswith(".py") and not f.startswith("tests/typing/")]

    return EvalTask(
        task_id=task_id,
        repo_path=repo_path.resolve(),
        base_commit=base_commit,
        test_patch=test_patch,
        # Set PYTHONPATH so pytest imports the isolated worktree's src/, not an installed package
        # Ignore pytest deprecation warnings so newer pytest versions don't abort on older test suites
        test_command=[
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-W",
            "ignore::pytest.PytestRemovedIn10Warning",
        ] + target_tests,
        issue_text=issue_description,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Extract an evaluation task from a git commit.")
    parser.add_argument("--repo", type=Path, default=Path("repos/click"), help="Path to git repository")
    parser.add_argument("--commit", type=str, default="762c97e", help="Commit SHA to extract from")
    parser.add_argument("--task-id", type=str, default="click-test-task", help="Task ID")
    parser.add_argument("--issue", type=str, default="Fix issue", help="Issue description")
    args = parser.parse_args()

    task = extract_task_from_commit(args.repo, args.commit, args.task_id, args.issue)
    print(f"Extracted task: {task.task_id}")
    print(f"Base commit: {task.base_commit}")
    print(f"Test command: {task.test_command}")
    print(f"Test patch length: {len(task.test_patch)} bytes")