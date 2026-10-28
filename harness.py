#!/usr/bin/env python3
"""
Minimal Git Worktree + Pytest Agent Evaluation Harness.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable


@dataclasses.dataclass(frozen=True)
class EvalTask:
    task_id: str
    repo_path: Path
    base_commit: str
    test_patch: str          # Git diff containing the new/reproducing test
    test_command: list[str]  # e.g., ["pytest", "tests/test_regression.py"]
    issue_text: str          # Prompt fed to the agent


@dataclasses.dataclass
class EvalResult:
    task_id: str
    baseline_failed: bool
    resolved: bool
    agent_patch: str
    stdout: str
    stderr: str
    duration_seconds: float = 0.0
    scores: dict[str, Any] = dataclasses.field(default_factory=dict)


def run_cmd(
    cmd: list[str],
    cwd: Path,
    timeout: int = 60,
    check: bool = False,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    # Force python to load the local worktree source directory
    env["PYTHONPATH"] = f"{cwd / 'src'}:{env.get('PYTHONPATH', '')}"
    if env_extra:
        env.update(env_extra)

    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=check,
    )


@contextlib.contextmanager
def git_worktree(repo_path: Path, commit: str):
    """Context manager to spawn and guarantee cleanup of a detached worktree."""
    worktree_dir = Path(tempfile.mkdtemp(prefix="agent_eval_"))
    # Git worktree needs the target path to not exist or be empty
    worktree_dir.rmdir()

    try:
        # Create detached worktree at target commit
        run_cmd(
            ["git", "worktree", "add", "--detach", str(worktree_dir), commit],
            cwd=repo_path,
            check=True,
        )
        yield worktree_dir
    finally:
        # Prune and remove worktree regardless of eval errors
        run_cmd(
            ["git", "worktree", "remove", "--force", str(worktree_dir)],
            cwd=repo_path,
        )
        shutil.rmtree(worktree_dir, ignore_errors=True)
        run_cmd(["git", "worktree", "prune"], cwd=repo_path)


def run_eval_task(
    task: EvalTask,
    agent_fn: Callable[[Path, str], Any],
) -> EvalResult:
    """Executes a single evaluation pipeline."""
    start_time = time.perf_counter()

    with git_worktree(task.repo_path, task.base_commit) as worktree:
        # 1. Apply and commit the test patch (reproduction test)
        apply_proc = subprocess.run(
            ["git", "apply", "-"],
            input=task.test_patch,
            cwd=worktree,
            text=True,
            capture_output=True,
        )
        if apply_proc.returncode != 0:
            raise RuntimeError(f"Failed to apply test patch: {apply_proc.stderr}")

        # Commit reproduction test so git diff HEAD captures ONLY the agent's modifications
        run_cmd(["git", "config", "user.email", "eval@micro-swe-bench.local"], cwd=worktree)
        run_cmd(["git", "config", "user.name", "Micro SWE-bench Harness"], cwd=worktree)
        run_cmd(["git", "add", "-A"], cwd=worktree)
        run_cmd(["git", "commit", "-m", "Add reproduction test"], cwd=worktree)

        # 2. Baseline Check: Confirm that the test currently FAILS
        baseline = run_cmd(task.test_command, cwd=worktree)
        baseline_failed = baseline.returncode != 0
        if not baseline_failed:
            duration = time.perf_counter() - start_time
            # If the test passes out of the box, the benchmark task is invalid
            return EvalResult(
                task_id=task.task_id,
                baseline_failed=False,
                resolved=False,
                agent_patch="",
                stdout=baseline.stdout,
                stderr=baseline.stderr,
                duration_seconds=round(duration, 2),
                scores={
                    "status": "invalid_baseline",
                    "baseline_failed": False,
                    "resolved": False,
                },
            )

        # 3. Invoke the Agent
        # Provide the issue text, the failing test command, and guidance to the agent
        display_args = ["pytest"]
        for arg in task.test_command:
            if arg == sys.executable or arg == "-m" or arg == "pytest":
                continue
            display_args.append(arg)
        test_cmd_str = " ".join(display_args)

        prompt = (
            f"Issue to resolve:\n{task.issue_text}\n\n"
            f"A reproduction test has been added to the repository that exposes this issue.\n"
            f"You can run the failing test with:\n"
            f"  {test_cmd_str}\n\n"
            f"Workflow:\n"
            f"1. Run the test command via `run_bash` to inspect the failure output and stack trace.\n"
            f"2. Inspect the relevant source implementation files under `src/` using `read_file`.\n"
            f"3. Make targeted, surgical fixes using `edit_file`.\n"
            f"4. Re-run the test command to verify that all tests pass without regressions.\n"
            f"5. Once tests pass, respond with a final summary."
        )
        agent_output = agent_fn(worktree, prompt)

        # 4. Detect and revert any unauthorized modifications to tests/ before verification
        tampered_proc = run_cmd(["git", "status", "--porcelain", "--", "tests/"], cwd=worktree)
        test_tampered = bool(tampered_proc.stdout.strip())
        if test_tampered:
            run_cmd(["git", "checkout", "HEAD", "--", "tests/"], cwd=worktree)
            run_cmd(["git", "clean", "-fd", "--", "tests/"], cwd=worktree)

        # Extract diff generated by the agent (excluding the committed test patch)
        diff_proc = run_cmd(["git", "diff", "HEAD"], cwd=worktree)
        agent_patch = diff_proc.stdout

        # 5. Verification: Run target test command (plus test_imports.py if present) to check resolution
        verify_cmd = list(task.test_command)
        if (worktree / "tests" / "test_imports.py").is_file() and "tests/test_imports.py" not in verify_cmd:
            verify_cmd.append("tests/test_imports.py")
        verification = run_cmd(verify_cmd, cwd=worktree)
        resolved = verification.returncode == 0
        duration = time.perf_counter() - start_time

        agent_scores: dict[str, Any] = {}
        if hasattr(agent_output, "to_dict"):
            agent_scores = agent_output.to_dict()
        elif isinstance(agent_output, dict):
            agent_scores = agent_output

        probe_overhead = (
            agent_scores.get("clef_bias_metrics", {}).get("probe_overhead_seconds", 0.0)
            if isinstance(agent_scores, dict)
            else 0.0
        )
        effective_duration = max(0.0, duration - probe_overhead)

        scores = {
            "task_id": task.task_id,
            "baseline_failed": True,
            "resolved": resolved,
            "test_tampered": test_tampered,
            "duration_seconds": round(effective_duration, 2),
            **agent_scores,
        }

        return EvalResult(
            task_id=task.task_id,
            baseline_failed=True,
            resolved=resolved,
            agent_patch=agent_patch,
            stdout=verification.stdout,
            stderr=verification.stderr,
            duration_seconds=round(effective_duration, 2),
            scores=scores,
        )


if __name__ == "__main__":
    from task_loader import extract_task_from_commit

    repo_dir = Path("repos/click")
    if not repo_dir.exists():
        print(f"Error: {repo_dir} not found. Run 'git clone https://github.com/pallets/click.git repos/click' first.")
        raise SystemExit(1)

    print("Testing evaluation harness with real task extraction from repos/click...")
    task = extract_task_from_commit(
        repo_path=repo_dir,
        fix_commit="762c97e",
        task_id="click-synopsis-brackets-check",
        issue_description="Verify bracket formatting in synopsis",
    )

    # Validate that baseline fails on an unmodified checkout
    with git_worktree(task.repo_path, task.base_commit) as wt:
        subprocess.run(["git", "apply", "-"], input=task.test_patch, cwd=wt, text=True, check=True)
        check = run_cmd(task.test_command, cwd=wt)
        print(f"Harness self-test -> Baseline failed as expected: {check.returncode != 0}")