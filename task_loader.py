# task_loader.py
from __future__ import annotations

from pathlib import Path
import subprocess
from harness import EvalTask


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

    target_tests = [f for f in test_files if f.endswith(".py")]

    return EvalTask(
        task_id=task_id,
        repo_path=repo_path.resolve(),
        base_commit=base_commit,
        test_patch=test_patch,
        # Set PYTHONPATH so pytest imports the isolated worktree's src/, not an installed package
        test_command=["python", "-m", "pytest", "-q"] + target_tests,
        issue_text=issue_description,
    )