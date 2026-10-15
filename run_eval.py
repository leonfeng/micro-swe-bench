# run_eval.py
from pathlib import Path
from agent import make_agent
from harness import run_eval_task
from task_loader import extract_task_from_commit

REPO_PATH = Path("repos/click")

# Curated benchmark suite
CLICK_TASKS = [
    {
        "task_id": "click-custom-choice-normalization",
        "fix_commit": "3bb10ba",
        "issue": (
            "When using `click.Choice` with `case_sensitive=False`, passing a valid "
            "choice with mixed casing fails validation when default values are processed. "
            "Normalize the value against choices during conversion."
        ),
    },
    {
        "task_id": "click-nested-context-forwarding",
        "fix_commit": "7a35c4f",
        "issue": (
            "Subcommands wrapped in a custom Group ignore context settings passed "
            "from the parent command when invoked via `invoke()`. Ensure context "
            "parameters cascade down properly."
        ),
    },
]

if __name__ == "__main__":
    agent = make_agent(
        model_name="RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead",
        base_url="http://localhost:30000/v1",
        max_turns=12,
    )

    for spec in CLICK_TASKS:
        print(f"\n--- Running Task: {spec['task_id']} ---")
        task = extract_task_from_commit(
            repo_path=REPO_PATH,
            fix_commit=spec["fix_commit"],
            task_id=spec["task_id"],
            issue_description=spec["issue"],
        )

        result = run_eval_task(task, agent)

        status = "PASSED" if result.resolved else "FAILED"
        print(f"Task: {result.task_id} -> Baseline Failed: {result.baseline_failed} | Result: {status}")
        if not result.resolved:
            print("Stderr:\n", result.stderr[:400])