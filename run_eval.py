#!/usr/bin/env python3
"""
Benchmark runner for Micro SWE-bench with pallets/click.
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

# Curated benchmark suite of 20 verified tasks from real pallets/click historical PRs
CLICK_TASKS = [
    {
        "task_id": "click-synopsis-choice-double-brackets",
        "fix_commit": "762c97e",
        "issue": (
            "CLI usage synopsis for optional or variadic arguments produces redundant double square brackets "
            "(e.g. `[[a|b|c]]...` or `[[%Y-%m-%d]]`) when the parameter's type already encloses its metavar in brackets."
        ),
    },
    {
        "task_id": "click-flag-value-type-condition",
        "fix_commit": "4fd2fea",
        "issue": (
            "When an option is configured with `is_flag=True` and an explicit `type` is also passed "
            "(such as `type=bool`, `type=click.BOOL`, or `type=str`), the flag's value when invoked is not "
            "properly derived from its default."
        ),
    },
    {
        "task_id": "click-style-copy-paste-errors",
        "fix_commit": "05b795c",
        "issue": (
            "ANSI text styling produces incorrect escape codes when `overline` or `italic` formatting "
            "is requested."
        ),
    },
    {
        "task_id": "click-short-help-abbreviation",
        "fix_commit": "f67c2bb",
        "issue": (
            "Generating short help text from command docstrings truncates awkwardly or leaves trailing "
            "punctuation when sentences contain abbreviations with periods or exceed the maximum length."
        ),
    },
    {
        "task_id": "click-sentinel-copy-pickle",
        "fix_commit": "f58ca3e",
        "issue": (
            "Internal sentinel singleton values (such as `UNSET` / `FLAG_NEEDS_VALUE`) do not preserve "
            "their singleton identity when copied (`copy.copy`, `copy.deepcopy`) or pickled (`pickle.dumps` / `pickle.loads`)."
        ),
    },
    {
        "task_id": "click-param-named-help",
        "fix_commit": "b67832c",
        "issue": (
            "When a command defines a user argument or option named `help`, invoking the command fails "
            "or conflicts with the built-in `--help` option handling."
        ),
    },
    {
        "task_id": "click-argument-param-collision-warning",
        "fix_commit": "3495fba",
        "issue": (
            "When a command defines multiple parameters or arguments that share the same internal parameter name, "
            "Click does not warn the developer about the parameter collision."
        ),
    },
    {
        "task_id": "click-style-color-validation",
        "fix_commit": "07c909f",
        "issue": (
            "Text styling does not properly validate color names or handle explicit `'black'` foreground/background "
            "colors consistently."
        ),
    },
    {
        "task_id": "click-package-name-resolution",
        "fix_commit": "bec5928",
        "issue": (
            "Using `@click.version_option()` without an explicit package name fails to detect the version when "
            "the top-level import module name differs from the installed distribution package name."
        ),
    },
    {
        "task_id": "click-deprecated-label-formatting",
        "fix_commit": "82f377c",
        "issue": (
            "Deprecated commands and options do not format their deprecation notice cleanly in generated help output."
        ),
    },
    {
        "task_id": "click-fish-multiline-completion",
        "fix_commit": "b7e5fd4",
        "issue": (
            "Fish shell completion fails with invalid syntax when a command or option help message spans multiple lines."
        ),
    },
    {
        "task_id": "click-parameter-source-eager-callbacks",
        "fix_commit": "7d05a59",
        "issue": (
            "Querying the parameter source inside an eager option callback returns the wrong source because "
            "the source is recorded too late during parameter processing."
        ),
    },
    {
        "task_id": "click-choice-shell-completion-normalization",
        "fix_commit": "32ae2ac",
        "issue": (
            "Shell tab-completion for `click.Choice` parameters does not respect case-insensitivity or "
            "`case_sensitive=False` normalization when matching candidate completions."
        ),
    },
    {
        "task_id": "click-help-formatter-write-usage",
        "fix_commit": "0551bf5",
        "issue": (
            "Formatting command usage output produces spurious whitespace or improper wrapping when the usage prefix "
            "or arguments are empty."
        ),
    },
    {
        "task_id": "click-show-defaults-flag-default-map",
        "fix_commit": "bc16dbf",
        "issue": (
            "When `show_default=True` is set on a flag option and a default value is provided via `default_map`, "
            "the help output displays the wrong default or omits it."
        ),
    },
    {
        "task_id": "click-empty-string-default-option",
        "fix_commit": "61f8101",
        "issue": (
            "When an option has `show_default=True` and its default value is an empty string `\"\"`, "
            "the default value is omitted from the help text instead of being shown."
        ),
    },
    {
        "task_id": "click-command-name-suffix-stripping",
        "fix_commit": "1496837",
        "issue": (
            "When a command name is inferred from a Python callback function whose name ends with `_cmd` or `_command` "
            "(or a group ending with `_grp` / `_group`), the suffix is not stripped when generating the CLI command name."
        ),
    },
    {
        "task_id": "click-param-type-info-dict-no-name",
        "fix_commit": "e003331",
        "issue": (
            "Serializing a custom parameter type via `to_info_dict()` raises an `AttributeError` if the custom subclass "
            "does not define a `name` attribute."
        ),
    },
    {
        "task_id": "click-is-bool-flag-evaluation",
        "fix_commit": "ee56925",
        "issue": (
            "An option configured with `is_flag=False` can still be treated as a boolean flag if its `default` value "
            "happens to be a boolean."
        ),
    },
    {
        "task_id": "click-progressbar-hidden-bars",
        "fix_commit": "e745081",
        "issue": (
            "When a progress bar is created with `hidden=True` or when output is not a terminal, updating and finishing "
            "the progress bar still performs unnecessary rendering or terminal output operations."
        ),
    },
]

# Suite of 10 harder multi-file, architectural, and complex state machine regression tasks
HARD_TASKS = [
    {
        "task_id": "click-nosuchcommand-fuzzy-suggestions",
        "fix_commit": "831c8f0",
        "issue": (
            "When an unknown subcommand is invoked on a group, Click raises a generic `UsageError` instead of a dedicated "
            "`NoSuchCommand` exception that suggests close matching command names."
        ),
    },
    {
        "task_id": "click-nonflag-option-empty-value",
        "fix_commit": "d314f45",
        "issue": (
            "Options configured with both `is_flag=False` and a `flag_value` cannot be passed on the command line "
            "without an explicit argument to use their `flag_value` or trigger prompting."
        ),
    },
    {
        "task_id": "click-suggest-possible-options-difflib",
        "fix_commit": "27ec938",
        "issue": (
            "When an unknown long option is passed on the CLI (such as a typo like `--verison` instead of `--version`), "
            "Click only suggests prefix matches rather than close fuzzy matches."
        ),
    },
    {
        "task_id": "click-decorator-optional-parentheses",
        "fix_commit": "74e7f70",
        "issue": (
            "Click command and group decorators require parentheses (`@click.command()`) and fail if applied directly "
            "to a function without parentheses (`@click.command`)."
        ),
    },
    {
        "task_id": "click-close-contexts-shell-completion",
        "fix_commit": "0ef55fd",
        "issue": (
            "During shell completion resolution, `Context` objects created while traversing commands and subcommands "
            "are not closed, leaving context resources open."
        ),
    },
    {
        "task_id": "click-zsh-completion-colons",
        "fix_commit": "a1235aa",
        "issue": (
            "Zsh shell completion output breaks when a completion item value contains a colon (`:`), because Zsh "
            "interprets unescaped colons as the delimiter between the value and its description."
        ),
    },
    {
        "task_id": "click-fish-completion-quoted-parameters",
        "fix_commit": "701b313",
        "issue": (
            "Fish shell completion script generation does not properly quote or escape parameter values and descriptions "
            "containing quotes or special characters."
        ),
    },
    {
        "task_id": "click-flag-envvar-type-reconciliation",
        "fix_commit": "9caedb9",
        "issue": (
            "Reading flag option values from environment variables produces inconsistent results when combined with "
            "non-boolean `flag_value`, `default`, or explicit `type` settings."
        ),
    },
    {
        "task_id": "click-powershell-shell-completion",
        "fix_commit": "27b3ee2",
        "issue": (
            "Click supports Bash, Zsh, and Fish shell completion, but lacks built-in PowerShell (`powershell`) "
            "shell completion support."
        ),
    },
    {
        "task_id": "click-gc-borrowed-stdout",
        "fix_commit": "051bb0f",
        "issue": (
            "When `get_pager_file()` or `echo_via_pager()` falls back to a borrowed stdout stream (for example when "
            "`PAGER` points to a missing executable on a TTY), garbage collection of the wrapper closes the caller's underlying stdout stream."
        ),
    },
]

TASK_SUITES = {
    "standard": CLICK_TASKS,
    "hard": HARD_TASKS,
    "all": CLICK_TASKS + HARD_TASKS,
}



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
    print(f"MICRO SWE-BENCH EVALUATION SUMMARY | Model: {run_data['model']}")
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

    clef_sum = summary.get("clef_bias_summary")
    if clef_sum and clef_sum.get("total_calls", 0) > 0:
        print("-" * 78)
        calls = clef_sum["total_calls"]
        biases = clef_sum["total_biases_detected"]
        rate = clef_sum["bias_lapse_rate"] * 100
        print(f"CLEF FLASH (SYSTEM 1) DECISION & COGNITIVE BIAS REPORT")
        print(f"Decisions: {calls} | Biases Detected: {biases} (Lapse Rate: {rate:.1f}%)")
        print(f"  • Anchoring Bias / Primacy Effect : {clef_sum.get('anchoring_bias_count', 0)}")
        print(f"  • Framing Effect                  : {clef_sum.get('framing_bias_count', 0)}")
        print(f"  • Overconfidence Effect           : {clef_sum.get('overconfidence_count', 0)}")
        print(f"  • Attribute Substitution          : {clef_sum.get('attribute_substitution_count', 0)}")

    print("=" * 78)


def main():
    parser = argparse.ArgumentParser(description="Run Micro SWE-bench evaluations on pallets/click.")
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
        "--timeout",
        type=float,
        default=float(os.getenv("OPENAI_TIMEOUT", "180.0")),
        help="Timeout in seconds for model API completions (default: $OPENAI_TIMEOUT or 180.0)",
    )
    parser.add_argument(
        "--resume",
        type=str,
        nargs="?",
        const="latest",
        default=None,
        help="Resume an evaluation run from existing results (path to run JSON file, or 'latest')",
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
        "--suite",
        choices=["standard", "hard", "all"],
        default=os.getenv("EVAL_SUITE", "standard"),
        help="Benchmark suite: 'standard' (20 standard tasks), 'hard' (10 multi-file/architectural tasks), or 'all' (30 tasks)",
    )
    parser.add_argument(
        "--tasks",
        type=str,
        default="all",
        help="Comma-separated list of task IDs to run, or 'all'",
    )
    parser.add_argument(
        "--agent-config",
        choices=["qwen-alone", "qwen-clef", "ds4-alone", "nemotron-alone", "solo"],
        default=os.getenv("AGENT_CONFIG", "nemotron-alone"),
        help="Agent configuration to evaluate: 'qwen-alone', 'qwen-clef', 'ds4-alone', 'nemotron-alone', or 'solo'",
    )
    parser.add_argument(
        "--clef-url",
        type=str,
        default=os.getenv("CLEF_URL", "http://0.0.0.0:8000/v1/systemone"),
        help="Clef Flash SystemOne endpoint (default: $CLEF_URL or http://0.0.0.0:8000/v1/systemone)",
    )
    parser.add_argument(
        "--compare",
        nargs="*",
        default=None,
        help="Compare evaluation runs. Pass two run JSON paths or leave blank to compare latest runs.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run baseline verification only without calling the LLM",
    )
    args = parser.parse_args()

    # Handle --compare mode if requested
    if args.compare is not None:
        from compare_evals import compare_runs
        if len(args.compare) >= 2:
            compare_runs([args.compare[0]], [args.compare[1]])
        else:
            runs_dir = Path(args.output_dir)
            all_json = sorted(runs_dir.glob("run_*.json"))
            if len(all_json) >= 2:
                compare_runs([str(all_json[-2])], [str(all_json[-1])])
            else:
                print("Error: Need at least two runs to compare.")
        return

    if not REPO_PATH.exists():
        print(f"Error: Target repository {REPO_PATH} does not exist.")
        print("Please run: git clone https://github.com/pallets/click.git repos/click")
        raise SystemExit(1)

    suite_tasks = TASK_SUITES.get(args.suite, CLICK_TASKS)
    selected_tasks = suite_tasks
    if args.tasks != "all":
        filter_ids = {t.strip() for t in args.tasks.split(",")}
        all_known = TASK_SUITES["all"]
        selected_tasks = [t for t in all_known if t["task_id"] in filter_ids]
        if not selected_tasks:
            print(f"Error: No tasks matched filter: {args.tasks}")
            raise SystemExit(1)

    run_id = str(uuid.uuid4())
    start_time = time.time()
    results: list[dict] = []
    completed_task_ids: set[str] = set()

    # Handle resume functionality
    if args.resume:
        resume_file = args.output_dir / "latest.json" if args.resume == "latest" else Path(args.resume)
        if resume_file.exists():
            try:
                with open(resume_file, "r", encoding="utf-8") as f:
                    prev_data = json.load(f)
                run_id = prev_data.get("run_id", run_id)
                results = prev_data.get("tasks", [])
                completed_task_ids = {t["task_id"] for t in results if t.get("resolved") or not t.get("scores", {}).get("error")}
                print(f"[Resume] Resuming run {run_id}. Found {len(completed_task_ids)} previously evaluated tasks.")
            except Exception as e:
                print(f"[Resume Warning] Could not parse resume file {resume_file}: {e}")

    def build_current_record() -> dict:
        total_duration = time.time() - start_time
        total_tasks = len(results)
        resolved_count = sum(1 for r in results if r.get("resolved"))
        pass_at_1 = resolved_count / max(total_tasks, 1)

        total_tokens = sum(
            r.get("scores", {}).get("tokens", {}).get("total_tokens", 0) for r in results
        )
        total_turns = sum(
            r.get("scores", {}).get("total_turns", 0) for r in results
        )
        avg_turns = total_turns / max(total_tasks, 1)

        clef_calls = sum(r.get("scores", {}).get("clef_bias_metrics", {}).get("total_calls", 0) for r in results)
        biased_calls = sum(r.get("scores", {}).get("clef_bias_metrics", {}).get("biased_calls_count", 0) for r in results)
        anchoring_cnt = sum(r.get("scores", {}).get("clef_bias_metrics", {}).get("anchoring_bias_count", 0) for r in results)
        framing_cnt = sum(r.get("scores", {}).get("clef_bias_metrics", {}).get("framing_bias_count", 0) for r in results)
        overconf_cnt = sum(r.get("scores", {}).get("clef_bias_metrics", {}).get("overconfidence_count", 0) for r in results)
        attr_sub_cnt = sum(r.get("scores", {}).get("clef_bias_metrics", {}).get("attribute_substitution_count", 0) for r in results)
        total_biases = anchoring_cnt + framing_cnt + overconf_cnt + attr_sub_cnt
        bias_lapse_rate = round(biased_calls / max(clef_calls, 1), 3)

        clef_bias_summary = {
            "total_calls": clef_calls,
            "biased_calls_count": biased_calls,
            "total_biases_detected": total_biases,
            "bias_lapse_rate": bias_lapse_rate,
            "anchoring_bias_count": anchoring_cnt,
            "framing_bias_count": framing_cnt,
            "overconfidence_count": overconf_cnt,
            "attribute_substitution_count": attr_sub_cnt,
        }

        return {
            "run_id": run_id,
            "timestamp": datetime.datetime.now().isoformat(),
            "model": args.model,
            "suite": args.suite,
            "agent_config": args.agent_config,
            "dry_run": args.dry_run,
            "clef_url": args.clef_url if args.agent_config == "qwen-clef" else None,
            "base_url": args.base_url,
            "bwrap_enabled": not args.no_bwrap,
            "summary": {
                "total_tasks": total_tasks,
                "resolved_tasks": resolved_count,
                "pass_at_1": pass_at_1,
                "avg_turns": round(avg_turns, 2),
                "total_tokens": total_tokens,
                "total_duration_seconds": round(total_duration, 2),
                "clef_bias_summary": clef_bias_summary if (args.agent_config == "qwen-clef" or clef_calls > 0) else None,
            },
            "tasks": results,
        }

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
            timeout=args.timeout,
            agent_config=args.agent_config,
            clef_url=args.clef_url,
        )

    print(f"\n[Micro SWE-bench] Starting Run ID: {run_id}")
    if args.agent_config == "qwen-clef":
        config_label = "Qwen + Clef Flash (System 1/2)"
    elif args.agent_config == "ds4-alone":
        config_label = "DeepSeek V4 Flash Solo"
    elif args.agent_config == "nemotron-alone":
        config_label = "Nemotron 3.5 Super VL Solo"
    elif args.agent_config == "qwen-alone":
        config_label = "Qwen Alone"
    else:
        config_label = f"Solo ({args.agent_config})"
    print(f"Configuration: {config_label} | Suite: {args.suite} ({len(selected_tasks)} tasks) | Model: {args.model}")
    print(f"Reasoning Endpoint: {args.base_url} | Request Timeout: {args.timeout}s")
    if args.agent_config == "qwen-clef":
        print(f"Clef Flash Endpoint: {args.clef_url}")
    print(f"Sandbox: {'Disabled' if args.no_bwrap else 'Bubblewrap (bwrap)'} | Tasks: {len(selected_tasks)}")

    for spec in selected_tasks:
        task_id = spec["task_id"]
        if task_id in completed_task_ids:
            print(f"\n--- Skipping Task: {task_id} (already evaluated) ---")
            continue

        print(f"\n--- Loading Task: {task_id} (Commit: {spec['fix_commit']}) ---")
        task_start = time.time()
        try:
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

            task_record = {
                "task_id": res.task_id,
                "baseline_failed": res.baseline_failed,
                "resolved": res.resolved,
                "duration_seconds": res.duration_seconds,
                "scores": res.scores,
                "agent_patch": res.agent_patch,
                "stdout": res.stdout,
                "stderr": res.stderr,
            }
        except Exception as err:
            import traceback
            tb = traceback.format_exc()
            duration = round(time.time() - task_start, 2)
            print(f"[ERROR] Task {task_id} failed with unhandled exception: {err}")
            task_record = {
                "task_id": task_id,
                "baseline_failed": True,
                "resolved": False,
                "duration_seconds": duration,
                "scores": {
                    "task_id": task_id,
                    "baseline_failed": True,
                    "resolved": False,
                    "duration_seconds": duration,
                    "error": str(err),
                },
                "agent_patch": "",
                "stdout": "",
                "stderr": f"Unhandled harness exception:\n{tb}",
            }

        results.append(task_record)
        completed_task_ids.add(task_id)

        # Incrementally persist after EVERY single task (unless running in --dry-run mode)
        if not args.dry_run:
            current_record = build_current_record()
            saved_file = save_run_scores(args.output_dir, current_record)
            print(f"[Persisted] Progress saved to {saved_file}")

    final_record = build_current_record()
    print_summary_table(final_record)
    if args.dry_run:
        print("\nDry-run baseline verification complete (no run files written).")
    else:
        print(f"\nEvaluation complete. Full run scores saved to: {args.output_dir / 'latest.json'}")


if __name__ == "__main__":
    main()