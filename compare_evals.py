#!/usr/bin/env python3
"""
Comparison tool for Micro SWE-bench evaluation runs.
Compares configurations: Qwen alone (baseline) vs Clef Flash (System 1) + Qwen (System 2).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_run(path: Path | str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def format_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    m = int(seconds // 60)
    s = seconds % 60
    return f"{m}m {s:.1f}s"


def classify_run_config(data: dict[str, Any]) -> str:
    """Classifies a run as 'qwen-alone' or 'qwen-clef'."""
    cfg = data.get("agent_config")
    if cfg in ("qwen-alone", "qwen-clef"):
        return cfg
    if data.get("clef_url") or data.get("summary", {}).get("clef_bias_summary"):
        return "qwen-clef"
    for t in data.get("tasks", []):
        if t.get("scores", {}).get("clef_bias_metrics", {}).get("total_calls", 0) > 0:
            return "qwen-clef"
    return "qwen-alone"


def find_runs_by_query(
    runs_dir: Path,
    model_or_config: str | None = None,
    min_tasks: int = 10,
    suite: str | None = None,
) -> list[tuple[Path, dict[str, Any]]]:
    """
    Scans runs_dir, groups files by run_id (taking the final state for each run),
    and filters runs matching a model/config query and suite.
    """
    runs_by_id: dict[str, tuple[Path, dict[str, Any]]] = {}

    for path in sorted(runs_dir.glob("run_*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            rid = data.get("run_id")
            tasks = data.get("tasks", [])
            if not rid or len(tasks) < min_tasks:
                continue
            if suite and data.get("suite") != suite:
                continue
            if model_or_config:
                m = (data.get("model") or "").lower()
                c = (data.get("agent_config") or "").lower()
                q = model_or_config.lower()
                if q not in m and q not in c:
                    continue

            # Keep the latest / most complete file for this run_id
            if rid not in runs_by_id or len(tasks) >= len(runs_by_id[rid][1].get("tasks", [])):
                runs_by_id[rid] = (path, data)
        except Exception:
            continue

    return sorted(runs_by_id.values(), key=lambda item: item[0].name)


def find_full_runs(
    runs_dir: Path,
    min_tasks: int = 10,
) -> tuple[list[tuple[Path, dict[str, Any]]], list[tuple[Path, dict[str, Any]]]]:
    """
    Scans runs_dir, groups files by run_id (taking the final state for each run),
    and separates complete runs (>= min_tasks) into baseline and paired lists.
    """
    runs_by_id: dict[str, tuple[Path, dict[str, Any]]] = {}

    for path in sorted(runs_dir.glob("run_*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            rid = data.get("run_id")
            tasks = data.get("tasks", [])
            if not rid or len(tasks) < min_tasks:
                continue

            # Keep the latest / most complete file for this run_id
            if rid not in runs_by_id or len(tasks) >= len(runs_by_id[rid][1].get("tasks", [])):
                runs_by_id[rid] = (path, data)
        except Exception:
            continue

    baseline_runs: list[tuple[Path, dict[str, Any]]] = []
    paired_runs: list[tuple[Path, dict[str, Any]]] = []

    # Sort runs chronologically by file creation/timestamp
    sorted_runs = sorted(runs_by_id.values(), key=lambda item: item[0].name)

    for path, data in sorted_runs:
        cfg = classify_run_config(data)
        if cfg == "qwen-clef":
            paired_runs.append((path, data))
        else:
            baseline_runs.append((path, data))

    return baseline_runs, paired_runs


def compare_runs(
    run_a_inputs: list[Path | str | dict[str, Any]],
    run_b_inputs: list[Path | str | dict[str, Any]],
    label_a: str | None = None,
    label_b: str | None = None,
) -> None:
    """Compares two sets of evaluation runs."""
    runs_a = [r if isinstance(r, dict) else load_run(r) for r in run_a_inputs]
    runs_b = [r if isinstance(r, dict) else load_run(r) for r in run_b_inputs]

    if not runs_a or not runs_b:
        print("Error: Need at least one valid run for both configurations to compare.")
        return

    n_a = len(runs_a)
    n_b = len(runs_b)

    if label_a is None:
        m_a = runs_a[0].get("model") or runs_a[0].get("agent_config") or "Run A"
        label_a = Path(m_a).name if "/" in m_a else m_a
    if label_b is None:
        m_b = runs_b[0].get("model") or runs_b[0].get("agent_config") or "Run B"
        label_b = Path(m_b).name if "/" in m_b else m_b

    # Calculate aggregate averages for A
    pass_a = sum(r["summary"]["pass_at_1"] for r in runs_a) / n_a
    avg_turns_a = sum(r["summary"]["avg_turns"] for r in runs_a) / n_a
    avg_time_a = sum(r["summary"]["total_duration_seconds"] for r in runs_a) / n_a
    avg_tokens_a = sum(r["summary"]["total_tokens"] for r in runs_a) / n_a

    # Calculate aggregate averages for B
    pass_b = sum(r["summary"]["pass_at_1"] for r in runs_b) / n_b
    avg_turns_b = sum(r["summary"]["avg_turns"] for r in runs_b) / n_b
    avg_time_b = sum(r["summary"]["total_duration_seconds"] for r in runs_b) / n_b
    avg_tokens_b = sum(r["summary"]["total_tokens"] for r in runs_b) / n_b

    # Extract Clef bias statistics from B
    clef_calls = 0
    anchoring_biases = 0
    framing_biases = 0
    overconfidence_biases = 0
    attr_substitution_biases = 0
    total_biases = 0

    for r in runs_b:
        bias_sum = r.get("summary", {}).get("clef_bias_summary", {})
        if bias_sum:
            clef_calls += bias_sum.get("total_calls", 0)
            anchoring_biases += bias_sum.get("anchoring_bias_count", 0)
            framing_biases += bias_sum.get("framing_bias_count", 0)
            overconfidence_biases += bias_sum.get("overconfidence_count", 0)
            attr_substitution_biases += bias_sum.get("attribute_substitution_count", 0)
            total_biases += bias_sum.get("total_biases_detected", 0)
        else:
            for t in r.get("tasks", []):
                m = t.get("scores", {}).get("clef_bias_metrics", {})
                clef_calls += m.get("total_calls", 0)
                anchoring_biases += m.get("anchoring_bias_count", 0)
                framing_biases += m.get("framing_bias_count", 0)
                overconfidence_biases += m.get("overconfidence_count", 0)
                attr_substitution_biases += m.get("attribute_substitution_count", 0)
                total_biases += m.get("total_biases_detected", 0)

    # Print Comparative Executive Summary
    title_a = f"{label_a} (N={n_a})" if n_a > 1 else label_a
    title_b = f"{label_b} (N={n_b})" if n_b > 1 else label_b

    print("\n" + "=" * 88)
    print(f"CONFIGURATION COMPARISON: {title_a} vs. {title_b}")
    print("=" * 88)
    print(f"{'Metric':<30} | {title_a:<22} | {title_b:<22} | {'Delta':<12}")
    print("-" * 88)

    delta_pass = (pass_b - pass_a) * 100
    delta_pass_str = f"{'+' if delta_pass >= 0 else ''}{delta_pass:.1f}%"
    total_tasks_sample = len(runs_a[0].get("tasks", []))
    resolved_a_str = f"{pass_a * 100:5.1f}% ({pass_a * total_tasks_sample:.1f}/{total_tasks_sample})"
    resolved_b_str = f"{pass_b * 100:5.1f}% ({pass_b * total_tasks_sample:.1f}/{total_tasks_sample})"
    print(f"{'Pass@1 Accuracy':<30} | {resolved_a_str:<22} | {resolved_b_str:<22} | {delta_pass_str:<12}")

    delta_time = avg_time_b - avg_time_a
    pct_time = (delta_time / max(avg_time_a, 1)) * 100
    delta_time_str = f"{'+' if delta_time >= 0 else ''}{pct_time:.1f}%"
    print(f"{'Total Benchmark Runtime':<30} | {format_duration(avg_time_a):<22} | {format_duration(avg_time_b):<22} | {delta_time_str:<12}")

    delta_turns = avg_turns_b - avg_turns_a
    delta_turns_str = f"{'+' if delta_turns >= 0 else ''}{delta_turns:.1f}"
    print(f"{'Average Turns / Task':<30} | {avg_turns_a:<22.1f} | {avg_turns_b:<22.1f} | {delta_turns_str:<12}")

    delta_tokens = avg_tokens_b - avg_tokens_a
    pct_tokens = (delta_tokens / max(avg_tokens_a, 1)) * 100
    delta_tokens_str = f"{'+' if delta_tokens >= 0 else ''}{pct_tokens:.1f}%"
    print(f"{'Total Token Spend':<30} | {int(avg_tokens_a):<22,} | {int(avg_tokens_b):<22,} | {delta_tokens_str:<12}")
    print("=" * 88)

    # Clef Flash Cognitive Bias Diagnostics
    if clef_calls > 0:
        lapse_rate = (total_biases / clef_calls) * 100
        print("\n" + "=" * 88)
        print("CLEF FLASH (SYSTEM 1) COGNITIVE BIAS REPORT")
        print("=" * 88)
        print(f"Total System 1 Decisions: {clef_calls:,}")
        print(f"Total Cognitive Biases Detected: {total_biases:,} (Lapse Rate: {lapse_rate:.1f}%)")
        print("-" * 88)
        print(f"  • Anchoring Bias / Primacy Effect (Option order sensitivity): {anchoring_biases}")
        print(f"  • Framing Effect (Surface wording / format sensitivity)     : {framing_biases}")
        print(f"  • Overconfidence Effect (Extreme confidence on uncertainty) : {overconfidence_biases}")
        print(f"  • Attribute Substitution (Superficial lexical matching)     : {attr_substitution_biases}")
        print("=" * 88)

    # Detailed Task-by-Task Outcome Comparison
    all_tids: list[str] = []
    for r in runs_a + runs_b:
        for t in r.get("tasks", []):
            tid = t.get("task_id")
            if tid and tid not in all_tids:
                all_tids.append(tid)

    print("\n" + "=" * 88)
    print("TASK-BY-TASK OUTCOME MATRIX")
    print("=" * 88)
    print(f"{'Task ID':<42} | {title_a:<16} | {title_b:<18} | {'Impact':<12}")
    print("-" * 88)

    improved_count = 0
    regressed_count = 0
    consistent_pass = 0
    consistent_fail = 0
    same_count = 0

    for tid in all_tids:
        res_a_list = [t.get("resolved", False) for r in runs_a for t in r.get("tasks", []) if t.get("task_id") == tid]
        res_b_list = [t.get("resolved", False) for r in runs_b for t in r.get("tasks", []) if t.get("task_id") == tid]
        time_a_list = [t.get("duration_seconds", 0.0) for r in runs_a for t in r.get("tasks", []) if t.get("task_id") == tid]
        time_b_list = [t.get("duration_seconds", 0.0) for r in runs_b for t in r.get("tasks", []) if t.get("task_id") == tid]

        pass_a_cnt = sum(res_a_list)
        pass_b_cnt = sum(res_b_list)
        avg_t_a = sum(time_a_list) / max(len(time_a_list), 1)
        avg_t_b = sum(time_b_list) / max(len(time_b_list), 1)

        if n_a == 1 and n_b == 1:
            str_a = f"{'PASS' if pass_a_cnt else 'FAIL'} ({avg_t_a:.0f}s)"
            str_b = f"{'PASS' if pass_b_cnt else 'FAIL'} ({avg_t_b:.0f}s)"
            if not pass_a_cnt and pass_b_cnt:
                impact = "RESOLVED (+)"
                improved_count += 1
            elif pass_a_cnt and not pass_b_cnt:
                impact = "REGRESSED (-)"
                regressed_count += 1
            elif pass_a_cnt and pass_b_cnt:
                impact = "SAME (PASS)"
                consistent_pass += 1
            else:
                impact = "SAME (FAIL)"
                consistent_fail += 1
        else:
            str_a = f"{pass_a_cnt}/{n_a} ({avg_t_a:.0f}s)"
            str_b = f"{pass_b_cnt}/{n_b} ({avg_t_b:.0f}s)"
            if pass_b_cnt > pass_a_cnt:
                impact = f"IMPROVED (+{pass_b_cnt - pass_a_cnt})"
                improved_count += 1
            elif pass_b_cnt < pass_a_cnt:
                impact = f"REGRESSED (-{pass_a_cnt - pass_b_cnt})"
                regressed_count += 1
            elif pass_a_cnt == n_a and pass_b_cnt == n_b:
                impact = "CONSISTENT (PASS)"
                consistent_pass += 1
            elif pass_a_cnt == 0 and pass_b_cnt == 0:
                impact = "CONSISTENT (FAIL)"
                consistent_fail += 1
            else:
                impact = "SAME"
                same_count += 1

        print(f"{tid:<42} | {str_a:<16} | {str_b:<18} | {impact:<12}")

    print("=" * 88)
    summary_parts = []
    if improved_count:
        summary_parts.append(f"{improved_count} Improved (+)")
    if regressed_count:
        summary_parts.append(f"{regressed_count} Regressed (-)")
    if consistent_pass:
        summary_parts.append(f"{consistent_pass} Consistent Pass")
    if consistent_fail:
        summary_parts.append(f"{consistent_fail} Consistent Fail")
    if same_count:
        summary_parts.append(f"{same_count} Same Partial")

    print(f"Summary: {', '.join(summary_parts)}.")
    print("=" * 88 + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="Compare Micro SWE-bench runs (Qwen alone vs Clef + Qwen)."
    )
    parser.add_argument(
        "-n",
        "--last-n",
        type=int,
        default=None,
        help="Select the last N full runs for baseline and paired configurations (e.g. -n 3).",
    )
    parser.add_argument(
        "--model-a",
        type=str,
        default=None,
        help="Model or config name filter for group A (e.g. 'deepseek-v4-flash').",
    )
    parser.add_argument(
        "--model-b",
        type=str,
        default=None,
        help="Model or config name filter for group B (e.g. 'nemotron-3.5-super-vl').",
    )
    parser.add_argument(
        "--suite",
        type=str,
        default=None,
        help="Benchmark suite filter (e.g. 'hard' or 'standard').",
    )
    parser.add_argument(
        "--baseline",
        nargs="*",
        default=None,
        help="One or more baseline run JSON files (Group A). Optional.",
    )
    parser.add_argument(
        "--paired",
        nargs="*",
        default=None,
        help="One or more paired run JSON files (Group B). Optional.",
    )
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=Path("runs"),
        help="Directory containing run JSON files (default: runs/).",
    )
    parser.add_argument(
        "runs",
        nargs="*",
        help="Positional run files (if two are passed: run_a run_b).",
    )
    args = parser.parse_args()

    baseline_files = args.baseline
    paired_files = args.paired

    # 1. If explicit positional runs are given without flags:
    if not baseline_files and not paired_files and len(args.runs) >= 2:
        baseline_files = [args.runs[0]]
        paired_files = [args.runs[1]]

    # 2. If model-a and model-b are provided, filter by model query
    n = args.last_n if args.last_n is not None else 1
    if args.model_a or args.model_b:
        if args.model_a and not baseline_files:
            runs_a = find_runs_by_query(args.runs_dir, args.model_a, suite=args.suite)
            if not runs_a:
                print(f"Error: No full runs found matching model-a '{args.model_a}'.")
                return
            baseline_files = [p for p, _ in runs_a[-n:]]
        if args.model_b and not paired_files:
            runs_b = find_runs_by_query(args.runs_dir, args.model_b, suite=args.suite)
            if not runs_b:
                print(f"Error: No full runs found matching model-b '{args.model_b}'.")
                return
            paired_files = [p for p, _ in runs_b[-n:]]

    # 3. If either baseline or paired is not specified, auto-discover full runs
    if not baseline_files or not paired_files:
        full_alone, full_clef = find_full_runs(args.runs_dir)

        if not full_alone and not full_clef:
            print(f"Error: No full evaluation runs found in {args.runs_dir}.")
            return

        if not baseline_files:
            if not full_alone:
                print(f"Error: No full baseline (Qwen alone) runs found in {args.runs_dir}.")
                return
            selected_alone = full_alone[-n:]
            baseline_files = [p for p, _ in selected_alone]

        if not paired_files:
            if not full_clef:
                print(f"Error: No full paired (Clef + Qwen) runs found in {args.runs_dir}.")
                return
            selected_clef = full_clef[-n:]
            paired_files = [p for p, _ in selected_clef]

        print(f"Auto-selected last {len(baseline_files)} baseline run(s):")
        for p in baseline_files:
            print(f"  • {p if isinstance(p, str) else p.name}")
        print(f"Auto-selected last {len(paired_files)} paired run(s):")
        for p in paired_files:
            print(f"  • {p if isinstance(p, str) else p.name}")

    compare_runs(baseline_files, paired_files)


if __name__ == "__main__":
    main()
