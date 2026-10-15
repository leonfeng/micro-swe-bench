#!/usr/bin/env python3
"""
Benchmark runner for Mini SWE-bench with pallets/click.
Executes evaluation tasks, computes multi-layer metrics, and persists run scores.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
import time
import uuid

from agent import make_agent
from harness import EvalResult, run_eval_task
from task_loader import extract_task_from_commit

REPO_PATH = Path("repos/click")

# Curated benchmark suite from real pallets/click historical PRs
CLICK_TASKS = [
    {
        "task_id": "click-synopsis-choice-double-brackets",
        "fix_commit": "762c97e",
        "issue": (
            "Fix CLI usage synopsis for optional arguments producing double square brackets "
            "`[[a|b|c]]...` whose type already brackets their metavar (e.g. `Choice` or `DateTime`). "
            "Ensure outer brackets are reused rather than duplicated."
        ),
    },
    {
        "task_id": "click-flag-value-type-condition",
        "fix_commit": "4fd2fea",
        "issue": (
            "When defining an option with `is_flag=True` and an explicit `type` is provided "
            "(e.g., `type=bool` or `click.BOOL`), `flag_value` is not properly defaulted to "
            "`not self.default`. Ensure `flag_value` is correctly assigned."
        ),
    },
    {
        "task_id": "click-empty-prompt-suffix-rendering",
        "fix_commit": "812b800",
        "issue": (
            "When `click.prompt` or `click.confirm` is called with an empty `prompt_suffix=''`, "
            "trailing spaces are improperly trimmed or appended, causing erroneous output formatting "
            "between stdout and stderr. Fix prompt rendering when `prompt_suffix` is empty."
        ),
    },
]


def save_run_scores(
    output_dir: Path,
    run_data: dict,
) -> Path:
    """Saves run metrics and scores to a timestamped JSON file and updates latest.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    run_file = output_dir / f"run_{timestamp_str}_{run_data['run_id'][:8]}.json"
    latest_file = output_dir / "latest.json"

    with open(run_file, "w", encoding="utf-8") as f:
        json.dump(run_data, f, indent=2)

    with open(latest_file, "w", encoding="utf-8") as f:
        json.dump(run_data, f, indent=2)

    return run_file


def print_summary_table(run_data: dict) -> None:
    """Prints a structured summary of the benchmark run."""
    summary = run_data["summary"]
    print("\n" + "=" * 78)
    print(f"MINI SWE-BENCH EVALUATION SUMMARY | Model: {run_data['model']}")
    print("=" * 78)
    print(f"Tasks Evaluated: {summary['total_tasks']} | Resolved: {summary['resolved_tasks']} | Pass@1: {summary['pass_at_1'] * 100:.1f}%")
    print(f"Avg Turns: {summary['avg_turns']:.1f} | Total Tokens: {summary['total_tokens']:,} | Total Time: {summary['total_duration_seconds']:.1f}s")
    print("-" * 78)
    print(f"{'Task ID':<42} {'Baseline':<10} {'Resolved':<10} {'Turns':<7} {'Time':<7}")
    print("-" * 78)

    for task in run_data["tasks"]:
        baseline_str = "FAILED (OK)" if task["baseline_failed"] else "INVALID"
        status_str = "PASS" if task["resolved"] else "FAIL"
        turns = task.get("scores", {}).get("total_turns", "-")
        duration = f"{task.get('duration_seconds', 0.0):.1f}s"
        print(f"{task['task_id']:<42} {baseline_str:<10} {status_str:<10} {str(turns):<7} {duration:<7}")

    print("=" * 78)


def main():
    parser = argparse.ArgumentParser(description="Run Mini SWE-bench evaluations on pallets/click.")
    parser.add_argument(
        "--model",
        type=str,
        default=os.getenv("MODEL_NAME", "RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead"),
        help="Model name to evaluate (default: $MODEL_NAME or RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead)",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default=os.getenv("OPENAI_BASE_URL", "http://localhost:30000/v1"),
        help="OpenAI-compatible base URL (default: $OPENAI_BASE_URL or http://localhost:30000/v1)",
    )
    parser.add_argument(
        "--api-key",
        type=str,
        default=os.getenv("OPENAI_API_KEY", "EMPTY"),
        help="API key for inference server (default: $OPENAI_API_KEY or EMPTY)",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=25,
        help="Maximum agent turns per task (default: 25)",
    )

    parser.add_argument(
        "--no-bwrap",
        action="store_true",
        help="Disable Bubblewrap sandbox containment",
    )
    parser.add_argument(
        "--strict-bwrap",
        action="store_true",
        help="Fail if Bubblewrap sandbox is unavailable instead of falling back",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("runs"),
        help="Directory to save run results (default: runs/)",
    )
    parser.add_argument(
        "--tasks",
        type=str,
        default="all",
        help="Comma-separated list of task IDs to run, or 'all'",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run baseline verification only without calling the LLM",
    )
    args = parser.parse_args()

    if not REPO_PATH.exists():
        print(f"Error: Target repository {REPO_PATH} does not exist.")
        print("Please run: git clone https://github.com/pallets/click.git repos/click")
        raise SystemExit(1)

    selected_tasks = CLICK_TASKS
    if args.tasks != "all":
        filter_ids = {t.strip() for t in args.tasks.split(",")}
        selected_tasks = [t for t in CLICK_TASKS if t["task_id"] in filter_ids]
        if not selected_tasks:
            print(f"Error: No tasks matched filter: {args.tasks}")
            raise SystemExit(1)

    run_id = str(uuid.uuid4())
    start_time = time.time()
    results: list[dict] = []

    if args.dry_run:
        agent_fn = lambda worktree, issue: None
    else:
        agent_fn = make_agent(
            model_name=args.model,
            base_url=args.base_url,
            api_key=args.api_key,
            max_turns=args.max_turns,
            use_bwrap=not args.no_bwrap,
            strict_bwrap=args.strict_bwrap,
        )

    print(f"\n[Mini SWE-bench] Starting Run ID: {run_id}")
    print(f"Model: {args.model} | Endpoint: {args.base_url}")
    print(f"Sandbox: {'Disabled' if args.no_bwrap else 'Bubblewrap (bwrap)'} | Tasks: {len(selected_tasks)}")

    for spec in selected_tasks:
        print(f"\n--- Loading Task: {spec['task_id']} (Commit: {spec['fix_commit']}) ---")
        task = extract_task_from_commit(
            repo_path=REPO_PATH,
            fix_commit=spec["fix_commit"],
            task_id=spec["task_id"],
            issue_description=spec["issue"],
        )

        res: EvalResult = run_eval_task(task, agent_fn)

        status = "RESOLVED" if res.resolved else "UNRESOLVED"
        print(f"Task: {res.task_id} -> Baseline Failed: {res.baseline_failed} | Result: {status} ({res.duration_seconds}s)")
        if not res.resolved and res.stderr:
            print("Target Test Stderr snippet:\n", res.stderr[:300].strip())

        results.append({
            "task_id": res.task_id,
            "baseline_failed": res.baseline_failed,
            "resolved": res.resolved,
            "duration_seconds": res.duration_seconds,
            "scores": res.scores,
            "agent_patch": res.agent_patch,
            "stdout": res.stdout,
            "stderr": res.stderr,
        })

    total_duration = time.time() - start_time
    total_tasks = len(results)
    resolved_count = sum(1 for r in results if r["resolved"])
    pass_at_1 = resolved_count / max(total_tasks, 1)

    # Aggregate token spend and turns
    total_tokens = sum(
        r.get("scores", {}).get("tokens", {}).get("total_tokens", 0) for r in results
    )
    total_turns = sum(
        r.get("scores", {}).get("total_turns", 0) for r in results
    )
    avg_turns = total_turns / max(total_tasks, 1)

    run_record = {
        "run_id": run_id,
        "timestamp": datetime.datetime.now().isoformat(),
        "model": args.model,
        "base_url": args.base_url,
        "bwrap_enabled": not args.no_bwrap,
        "summary": {
            "total_tasks": total_tasks,
            "resolved_tasks": resolved_count,
            "pass_at_1": pass_at_1,
            "avg_turns": round(avg_turns, 2),
            "total_tokens": total_tokens,
            "total_duration_seconds": round(total_duration, 2),
        },
        "tasks": results,
    }

    saved_path = save_run_scores(args.output_dir, run_record)
    print_summary_table(run_record)
    print(f"\nRun scores saved to: {saved_path}")


if __name__ == "__main__":
    main()