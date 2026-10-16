#!/usr/bin/env python3
"""
Comparison tool for Mini SWE-bench evaluation runs.
Compares configurations: Qwen alone vs Clef Flash (System 1) + Qwen (System 2).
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


def compare_runs(
    run_a_paths: list[Path | str],
    run_b_paths: list[Path | str],
    label_a: str = "Qwen Alone",
    label_b: str = "Clef Flash + Qwen",
) -> None:
    """Compares baseline runs against paired (Clef + Qwen) runs."""
    runs_a = [load_run(p) for p in run_a_paths]
    runs_b = [load_run(p) for p in run_b_paths]

    # Calculate aggregate averages for A
    n_a = len(runs_a)
    pass_a = sum(r["summary"]["pass_at_1"] for r in runs_a) / n_a
    avg_turns_a = sum(r["summary"]["avg_turns"] for r in runs_a) / n_a
    avg_time_a = sum(r["summary"]["total_duration_seconds"] for r in runs_a) / n_a
    avg_tokens_a = sum(r["summary"]["total_tokens"] for r in runs_a) / n_a

    # Calculate aggregate averages for B
    n_b = len(runs_b)
    pass_b = sum(r["summary"]["pass_at_1"] for r in runs_b) / n_b
    avg_turns_b = sum(r["summary"]["avg_turns"] for r in runs_b) / n_b
    avg_time_b = sum(r["summary"]["total_duration_seconds"] for r in runs_b) / n_b
    avg_tokens_b = sum(r["summary"]["total_tokens"] for r in runs_b) / n_b

    # Extract Clef bias statistics from B (if available)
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
            # Aggregate from tasks directly if summary key is missing
            for t in r.get("tasks", []):
                m = t.get("scores", {}).get("clef_bias_metrics", {})
                clef_calls += m.get("total_calls", 0)
                anchoring_biases += m.get("anchoring_bias_count", 0)
                framing_biases += m.get("framing_bias_count", 0)
                overconfidence_biases += m.get("overconfidence_count", 0)
                attr_substitution_biases += m.get("attribute_substitution_count", 0)
                total_biases += m.get("total_biases_detected", 0)

    # Print Comparative Executive Summary
    print("\n" + "=" * 86)
    print(f"CONFIGURATION COMPARISON: {label_a} vs. {label_b}")
    print("=" * 86)
    print(f"{'Metric':<30} | {label_a:<22} | {label_b:<22} | {'Delta':<12}")
    print("-" * 86)

    delta_pass = (pass_b - pass_a) * 100
    delta_pass_str = f"{'+' if delta_pass >= 0 else ''}{delta_pass:.1f}%"
    print(f"{'Pass@1 Accuracy':<30} | {pass_a * 100:6.1f}% ({int(pass_a*20)}/20)        | {pass_b * 100:6.1f}% ({int(pass_b*20)}/20)        | {delta_pass_str:<12}")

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
    print("=" * 86)

    # Clef Flash Cognitive Bias Diagnostics
    if clef_calls > 0:
        lapse_rate = (total_biases / clef_calls) * 100
        print("\n" + "=" * 86)
        print("CLEF FLASH (SYSTEM 1) COGNITIVE BIAS REPORT")
        print("=" * 86)
        print(f"Total System 1 Decisions: {clef_calls:,}")
        print(f"Total Cognitive Biases Detected: {total_biases:,} (Lapse Rate: {lapse_rate:.1f}%)")
        print("-" * 86)
        print(f"  • Anchoring Bias / Primacy Effect (Option order sensitivity): {anchoring_biases}")
        print(f"  • Framing Effect (Surface wording / format sensitivity)     : {framing_biases}")
        print(f"  • Overconfidence Effect (Extreme confidence on uncertainty) : {overconfidence_biases}")
        print(f"  • Attribute Substitution (Superficial lexical matching)     : {attr_substitution_biases}")
        print("=" * 86)

    # Detailed Task-by-Task Outcome Comparison
    # Pick the latest or representative run from each set
    rep_a = runs_a[-1]
    rep_b = runs_b[-1]
    tasks_a = {t["task_id"]: t for t in rep_a.get("tasks", [])}
    tasks_b = {t["task_id"]: t for t in rep_b.get("tasks", [])}
    all_ids = list(dict.fromkeys(list(tasks_a.keys()) + list(tasks_b.keys())))

    print("\n" + "=" * 86)
    print("TASK-BY-TASK OUTCOME MATRIX")
    print("=" * 86)
    print(f"{'Task ID':<38} | {label_a:<15} | {label_b:<15} | {'Impact':<12}")
    print("-" * 86)

    improved_count = 0
    regressed_count = 0
    same_count = 0

    for tid in all_ids:
        ta = tasks_a.get(tid, {})
        tb = tasks_b.get(tid, {})
        res_a = ta.get("resolved", False)
        res_b = tb.get("resolved", False)
        dur_a = ta.get("duration_seconds", 0.0)
        dur_b = tb.get("duration_seconds", 0.0)

        str_a = f"{'PASS' if res_a else 'FAIL'} ({dur_a:.0f}s)"
        str_b = f"{'PASS' if res_b else 'FAIL'} ({dur_b:.0f}s)"

        if not res_a and res_b:
            impact = "RESOLVED (+)"
            improved_count += 1
        elif res_a and not res_b:
            impact = "REGRESSED (-)"
            regressed_count += 1
        elif res_a and res_b:
            impact = "SAME (PASS)"
            same_count += 1
        else:
            impact = "SAME (FAIL)"
            same_count += 1

        print(f"{tid:<38} | {str_a:<15} | {str_b:<15} | {impact:<12}")

    print("=" * 86)
    print(f"Summary: {improved_count} Improved (+), {regressed_count} Regressed (-), {same_count} Unchanged.")
    print("=" * 86 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Compare Mini SWE-bench runs (Qwen alone vs Clef + Qwen).")
    parser.add_argument(
        "--baseline",
        nargs="+",
        help="One or more baseline run JSON files (Qwen alone).",
    )
    parser.add_argument(
        "--paired",
        nargs="+",
        help="One or more paired run JSON files (Clef Flash + Qwen).",
    )
    parser.add_argument(
        "runs",
        nargs="*",
        help="Positional run files (if two are passed: run_a run_b).",
    )
    args = parser.parse_args()

    baseline_files = args.baseline
    paired_files = args.paired

    if not baseline_files and not paired_files:
        if len(args.runs) >= 2:
            baseline_files = [args.runs[0]]
            paired_files = [args.runs[1]]
        elif len(args.runs) == 1:
            baseline_files = [args.runs[0]]
            paired_files = [args.runs[0]]
        else:
            # Default auto-discovery from runs/ directory
            runs_dir = Path("runs")
            all_json = sorted(runs_dir.glob("run_*.json"))
            if len(all_json) >= 2:
                # Find recent Qwen alone vs Paired runs
                baseline_files = [str(all_json[-2])]
                paired_files = [str(all_json[-1])]
                print(f"Auto-selected latest two runs: {baseline_files[0]} vs {paired_files[0]}")
            else:
                print("Error: Please provide at least two run JSON files to compare.")
                return

    compare_runs(baseline_files, paired_files)


if __name__ == "__main__":
    main()
