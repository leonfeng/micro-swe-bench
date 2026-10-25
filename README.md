# Mini SWE-bench

A lightweight, hermetic, and sub-second local evaluation harness for testing agentic coding capabilities in open-weight language models.

Rather than relying on heavy 100GB+ Docker environments and multi-minute container builds from full SWE-bench, Mini SWE-bench uses `git worktree` detachment, `PYTHONPATH` isolation, and Linux `bwrap` (Bubblewrap) containment around curated historical bug-fix commits from pure-Python libraries like [`pallets/click`](https://github.com/pallets/click).

---

## Key Features

* **Sub-Second Test Runs**: The entire Click test suite runs in under 2 seconds. A full agent evaluation across 10 iterations finishes in seconds rather than tens of minutes.
* **Hermetic & Zero-Cost Isolation**: Uses detached `git worktree` instances in `/tmp` sharing the local `.git` object store—no repository contamination and zero reinstall overhead across tasks.
* **Fail-First Baseline Verification**: Asserts that reproduction test patches strictly fail before the agent is invoked; if an evaluation task passes out-of-the-box, it is automatically discarded as invalid.
* **Bubblewrap (`bwrap`) Sandboxing**: Restricts the agent's bash execution by mounting the root filesystem as read-only, confining writes exclusively to the target worktree.
* **Three-Layer Scoring Framework**: Goes beyond a simple pass/fail metric by measuring syntactic discipline, context/token bloat ratio, and trajectory loop recovery.
* **Pluggable & Standardized**: Compatible with any OpenAI-compatible function calling endpoint (vLLM, SGLang, Ollama).

---

## Architecture

```
mini-swe-bench/
├── harness.py           # Worktree lifecycle, baseline assertions, and cleanup
├── agent.py             # Dual-process LLM tool loop + bwrap sandbox & tool policy guard
├── clef.py              # Clef Flash (System 1) client & counterfactual cognitive bias probes
├── compare_evals.py     # Multi-run comparison CLI, delta analysis & bias breakdown
├── task_loader.py       # Extracts tasks from Git commits (separates test vs src diffs)
├── run_eval.py          # Benchmark suite runner, scoring engine, and reporting
├── repos/
│   └── click/           # Local clone of pallets/click (gitignored)
├── runs/                # Timestamped JSON benchmark results (gitignored)
└── research/            # Development log (DEVLOG.md), research paper, and briefs
```

---

## Scoring Framework

Evaluates models across three distinct operational layers:

| Layer | What It Measures | Target Behavior |
| :--- | :--- | :--- |
| **Syntactic & Format Discipline** | Diff syntax, valid JSON tool calls, exact relative paths | 0 invalid tool calls or broken patches |
| **Context & Token Efficiency** | Targeted exploration vs. dumping entire files into context | Low input token spend and low read-to-write byte bloat ratio |
| **Trajectory Recovery** | How the model acts when a tool call returns an error or test failure | Pivots hypothesis without repeating identical commands |

---

## Quickstart

### 1. Prerequisites

* Linux (x86_64 or aarch64)
* Python 3.10+ (using [`uv`](https://github.com/astral-sh/uv) is recommended)
* `bwrap` (Bubblewrap) for command sandboxing (`sudo apt install bubblewrap`)
* Git

### 2. Setup Environment & Clone Click

```bash
# 1. Clone this repository
git clone https://github.com/leonfeng/mini-swe-bench.git
cd mini-swe-bench

# 2. Clone pallets/click into repos/click
git clone https://github.com/pallets/click.git repos/click

# 3. Create virtual environment and install test dependencies
uv venv .venv
source .venv/bin/activate
uv pip install pytest pytest-cov openai
```

> [!NOTE]
> **Ubuntu 24.04 (Noble) User Namespaces**: Ubuntu 24.04 restricts unprivileged user namespaces by default. To allow `bwrap` to establish unprivileged sandbox namespaces, run:
> ```bash
> sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
> ```
> If unprivileged namespaces remain restricted, `agent.py` will display a warning and safely fall back to uncontained subprocess execution.

---

## Usage

### 1. Dry Run (Verify Harness & Tasks)
Verify that all benchmark tasks extract properly, spin up worktrees, and confirm that the baseline tests fail as expected without making LLM calls:

```bash
python run_eval.py --dry-run
```

### 2. Run Evaluation Against a Local Model
Point the evaluation runner to any local inference server exposing an OpenAI-compatible function-calling endpoint (vLLM, SGLang, Ollama):

```bash
python run_eval.py \
  --model "Qwen/Qwen2.5-Coder-32B-Instruct" \
  --base-url "http://localhost:8000/v1" \
  --api-key "EMPTY" \
  --max-turns 15
```

Alternatively, configure via environment variables:
```bash
export OPENAI_BASE_URL="http://localhost:8000/v1"
export MODEL_NAME="Qwen/Qwen2.5-Coder-32B-Instruct"
export OPENAI_API_KEY="EMPTY"

python run_eval.py
```

### 3. Filter Specific Tasks
Run only a subset of curated tasks:

```bash
python run_eval.py --tasks click-flag-value-type-condition
```

### 4. Sandbox Options
* Disable sandboxing entirely: `--no-bwrap`
* Enforce strict sandboxing (aborts if `bwrap` cannot run): `--strict-bwrap`

### 5. Dual-Process Architecture (System 1 + System 2)
Mini SWE-bench supports evaluating a dual-process setup pairing **Clef Flash** (`clef-flash` fast intuition server) with **Qwen 2.5 Coder 32B** (deliberative reasoning):

```bash
# Evaluate dual-process paired agent (Qwen System 2 + Clef Flash System 1)
python run_eval.py \
  --agent-config qwen-clef \
  --base-url "http://localhost:30000/v1" \
  --clef-url "http://0.0.0.0:8000/v1/systemone"

# Evaluate baseline solo agent (Qwen alone)
python run_eval.py \
  --agent-config qwen-alone \
  --base-url "http://localhost:30000/v1"
```

### 6. Compare Benchmark Runs
Compare multiple runs to analyze Pass@1 deltas, task transitions, and System 1 cognitive bias rates:

```bash
# Automatically compare the last 3 runs of Qwen Alone against Clef Flash + Qwen
python compare_evals.py -n 3

# Or compare specific run JSON files directly
python compare_evals.py --baseline runs/run_baseline.json --paired runs/run_paired.json
```

---

## Curated Benchmark Tasks

The harness ships with a curated suite of **20 verified historical bug-fix tasks** from `pallets/click`, spanning all major subsystems:

| # | Task ID | Target Area | Description |
|---|---|---|---|
| 1 | `click-synopsis-choice-double-brackets` | `core.py` | Avoid double square brackets `[[a\|b\|c]]...` in usage synopsis for optional arguments. |
| 2 | `click-flag-value-type-condition` | `core.py` | Assign `flag_value` properly when `is_flag=True` and an explicit `type` is supplied. |
| 3 | `click-style-copy-paste-errors` | `termui.py` | Correct copy-paste errors in `click.style()` ANSI mappings for `overline` and `italic`. |
| 4 | `click-short-help-abbreviation` | `utils.py` | Cleanly truncate and abbreviate `short_help` without leaving orphaned punctuation. |
| 5 | `click-sentinel-copy-pickle` | `_utils.py` | Implement `__copy__`, `__deepcopy__`, and `__reduce__` for internal `_Sentinel` objects. |
| 6 | `click-param-named-help` | `core.py` | Allow user parameters named `help` to parse without collision with built-in help. |
| 7 | `click-argument-param-collision-warning` | `core.py` | Emit explicit warning when argument names collide with other parameters. |
| 8 | `click-style-color-validation` | `termui.py` | Validate color arguments in `click.style()` and handle explicit `black` color correctly. |
| 9 | `click-package-name-resolution` | `decorators.py` | Resolve `package_name` in `version_option` when module name differs from distribution. |
| 10 | `click-deprecated-label-formatting` | `core.py` | Cleanly format `(Deprecated)` label in option help records. |
| 11 | `click-fish-multiline-completion` | `shell_completion.py` | Sanitize newlines in option help strings for Fish shell completions. |
| 12 | `click-parameter-source-eager-callbacks` | `core.py` | Maintain correct `get_parameter_source()` during eager callback execution. |
| 13 | `click-choice-shell-completion-normalization` | `types.py` | Use `normalize_choice()` during shell autocompletion for case-insensitive `Choice`. |
| 14 | `click-help-formatter-write-usage` | `formatting.py` | Prevent `HelpFormatter.write_usage()` from emitting spurious trailing characters. |
| 15 | `click-show-defaults-flag-default-map` | `core.py` | Display default values properly for flags when supplied via `default_map`. |
| 16 | `click-empty-string-default-option` | `core.py` | Correctly display `""` in default help text when option default is an empty string. |
| 17 | `click-command-name-suffix-stripping` | `decorators.py` | Strip `_cmd` or `_command` suffixes when auto-generating command names from functions. |
| 18 | `click-param-type-info-dict-no-name` | `types.py` | Gracefully handle `ParamType.to_info_dict()` for custom types without a `name`. |
| 19 | `click-is-bool-flag-evaluation` | `core.py` | Ensure `Option.is_bool_flag` is strictly `False` whenever `is_flag=False`. |
| 20 | `click-progressbar-hidden-bars` | `termui.py` | Prevent unnecessary terminal renders when `click.progressbar(hidden=True)`. |


---

## Extracting New Tasks

You can extract an evaluation task from any historical Git commit that contains both a source fix and a regression test:

```bash
python task_loader.py \
  --repo repos/click \
  --commit 762c97e \
  --task-id click-my-custom-task \
  --issue "Description of the bug to resolve"
```

---

## Evaluation Results

Every evaluation run records a timestamped JSON file in `runs/run_<timestamp>_<id>.json` and mirrors to `runs/latest.json`.

Each report contains:
* Run metadata (timestamp, model name, base URL, configuration)
* Aggregate metrics (Pass@1, average turns, total tokens, duration)
* Per-task diagnostics (diff patch generated by the agent, tool call counts, bytes read/written, repeated command counts, test stdout/stderr)
* System 1 cognitive bias metrics (if Clef Flash was engaged)

---

## Empirical Results: Qwen Alone vs. Clef Flash + Qwen (N=3 Runs)

A multi-run comparative evaluation across 3 full 20-task runs of **Qwen Alone** vs. 3 full 20-task runs of **Clef Flash + Qwen** (`python compare_evals.py -n 3`) produced the following benchmark results:

### Aggregate Performance Comparison

| Metric | Qwen Alone (N=3) | Clef Flash + Qwen (N=3) | Delta |
| :--- | :--- | :--- | :--- |
| **Pass@1 Accuracy** | **81.7%** (16.3/20) | **85.0%** (17.0/20) | **+3.3%** |
| **Total Benchmark Runtime** | 99m 57.4s | 133m 18.9s | +33.4% |
| **Average Turns / Task** | 15.8 turns | 19.5 turns | +3.7 turns |
| **Total Token Spend** | 4,174,263 tokens | 5,715,822 tokens | +36.9% |

### Clef Flash (System 1) Cognitive Bias Breakdown

During paired runs, Clef Flash was consulted for decisions using counterfactual bias probes (testing for sensitivity to option ordering, phrasing framing, extreme overconfidence, and surface lexical substitution):

* **Total System 1 Decisions**: 248
* **Cognitive Biases Detected**: 24 (**9.7% Lapse Rate**)
  * **Overconfidence Effect** (extreme confidence on uncertain decisions): **9**
  * **Attribute Substitution** (superficial lexical matching over semantic criteria): **6**
  * **Framing Effect** (sensitivity to surface wording or format changes): **5**
  * **Anchoring Bias / Primacy Effect** (option presentation order sensitivity): **4**

### Task Outcome Transitions

```text
Summary: 3 Improved (+), 2 Regressed (-), 13 Consistent Pass, 2 Consistent Fail
```

| Task ID | Qwen Alone (N=3) | Clef Flash + Qwen (N=3) | Impact |
| :--- | :--- | :--- | :--- |
| `click-progressbar-hidden-bars` | 0/3 (0%) | **2/3 (66.7%)** | **IMPROVED (+2)** |
| `click-fish-multiline-completion` | 2/3 (66.7%) | **3/3 (100%)** | **IMPROVED (+1)** |
| `click-parameter-source-eager-callbacks` | 2/3 (66.7%) | **3/3 (100%)** | **IMPROVED (+1)** |
| `click-synopsis-choice-double-brackets` | 3/3 (100%) | 2/3 (66.7%) | REGRESSED (-1) |
| `click-param-type-info-dict-no-name` | 3/3 (100%) | 2/3 (66.7%) | REGRESSED (-1) |
| *13 Core Tasks (flags, styles, help, sentinel, etc.)* | 3/3 (100%) | 3/3 (100%) | CONSISTENT (PASS) |
| `click-param-named-help` | 0/3 (0%) | 0/3 (0%) | CONSISTENT (FAIL) |
| `click-argument-param-collision-warning` | 0/3 (0%) | 0/3 (0%) | CONSISTENT (FAIL) |

### Key Observations & Analytical Insights

1. **Accuracy Lift & Peak Runs**:
   Pairing Clef Flash as an intuitive System 1 decision guide lifted average Pass@1 from **81.7% to 85.0% (+3.3%)**, with individual runs achieving up to **90.0% (18/20)**.

2. **Breakthrough on Pathological Deadlocks (`click-progressbar-hidden-bars`)**:
   Under solo evaluation, Qwen 2.5 Coder consistently failed `click-progressbar-hidden-bars` (0/3), repeatedly falling into exploration loops and misattributing root causes within terminal rendering logic. In paired runs, Clef Flash provided decisive architectural guidance that steered Qwen to the correct abstraction layer, converting the task from complete failure to a **66.7% resolution rate (2/3)**.

3. **Cognitive Bias Resilience**:
   Clef Flash maintained strong stability across 248 real-world decisions with a low **9.7% bias lapse rate**. Overconfidence under uncertainty (9) and attribute substitution (6) formed the predominant error modes, while anchoring and framing biases remained negligible (4 and 5 occurrences, respectively).

4. **Latency & Resource Trade-offs**:
   The accuracy improvements come with measurable compute overhead: runtime increased by **+33.4%** (99m 57s vs. 133m 19s), average turns increased by **+3.7** (15.8 vs. 19.5), and total token consumption grew by **+36.9%** (4.17M vs. 5.72M). This overhead is driven by inter-agent tool roundtrips, deliberate multi-turn validation, and counterfactual probe evaluations.
