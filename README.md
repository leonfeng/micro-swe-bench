# Micro SWE-bench

A lightweight, hermetic, and sub-second local evaluation harness for testing agentic coding capabilities in open-weight language models.

Rather than relying on heavy 100GB+ Docker environments and multi-minute container builds from full SWE-bench, Micro SWE-bench uses detached `git worktree` isolation, `PYTHONPATH` source injection, and Linux `bwrap` (Bubblewrap) sandboxing around curated historical bug-fix commits from pure-Python libraries like [`pallets/click`](https://github.com/pallets/click).

---

## Why Micro SWE-bench?

Full SWE-bench requires spinning up separate Docker containers for each task instance, leading to large disk footprints, slow container builds, and network dependencies. Micro SWE-bench was designed for rapid, local, reproducible evaluation loops:

* **Sub-Second Test Runs**: The target test commands execute in milliseconds to seconds (e.g., Click test suite runs in <2s). An agent can execute 10 test iterations in under 20 seconds.
* **Hermetic & Zero-Cost Workspaces**: Ephemeral `git worktree` instances are created in `/tmp/agent_eval_*` directly from the local `.git` store in `<20ms`—no repository contamination, no branch switching, and zero reinstall overhead.
* **Fail-First Baseline Verification**: Before the agent touches the workspace, the harness strictly verifies that the reproduction test fails (`baseline_failed=True`). If a test passes out-of-the-box, the run is flagged as invalid.
* **OS-Level Bubblewrap (`bwrap`) Sandboxing**: The host filesystem `/` is mounted strictly read-only, while writes are confined exclusively to the ephemeral worktree.
* **Multi-Layer Diagnostic Metrics**: Evaluates models across syntactic discipline (valid JSON tool calls, exact paths), context efficiency (read-to-write byte ratio), and trajectory loop recovery.
* **Dual-Process & Multi-Model Support**: Evaluates standard single-model loops or dual-process cognitive architectures (pairing a fast System 1 intuition model with a deliberative System 2 coder).

---

## Architecture & Layout

```
micro-swe-bench/
├── harness.py           # Worktree lifecycle, baseline assertions, and cleanup
├── agent.py             # LLM tool loop, bwrap sandbox, and policy enforcement
├── clef.py              # Clef Flash (System 1) client & cognitive bias probes
├── compare_evals.py     # Multi-run comparison CLI, delta analysis & matrix reports
├── task_loader.py       # Extracts evaluation tasks from Git commits (test vs src diffs)
├── run_eval.py          # Benchmark suite runner, scoring engine, and persistence
├── repos/
│   └── click/           # Reference clone of pallets/click (gitignored)
├── runs/                # Timestamped JSON benchmark results (gitignored)
└── research/            # Development log (DEVLOG.md), research paper, and briefs
```

---

## Quickstart

### 1. Prerequisites

* **Operating System**: Linux (x86_64 or aarch64)
* **Python**: 3.10+ (using [`uv`](https://github.com/astral-sh/uv) is strongly recommended)
* **Sandboxing**: `bwrap` (Bubblewrap) — `sudo apt install bubblewrap`
* **Git**: Installed and available in `PATH`

### 2. Setup Environment & Reference Repository

```bash
# 1. Clone this repository
git clone https://github.com/leonfeng/micro-swe-bench.git
cd micro-swe-bench

# 2. Clone the reference library (pallets/click) into repos/click
git clone https://github.com/pallets/click.git repos/click

# 3. Create virtual environment and install dependencies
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

## Running Evaluations

### 1. Dry Run (Harness & Baseline Sanity Check)

Verify that tasks extract properly, spin up worktrees, and assert that baseline tests fail without sending any LLM requests:

```bash
# Dry-run standard suite (20 tasks)
python run_eval.py --dry-run --suite standard

# Dry-run hard suite (10 multi-file tasks)
python run_eval.py --dry-run --suite hard
```

### 2. Evaluating an OpenAI-Compatible Model (vLLM, SGLang, Ollama)

Point `run_eval.py` to any local or remote OpenAI-compatible function-calling endpoint:

```bash
python run_eval.py \
  --suite hard \
  --model "nemotron-3.5-super-vl" \
  --base-url "http://localhost:8000/v1" \
  --agent-config solo \
  --max-turns 20
```

Alternatively, configure using environment variables:

```bash
export OPENAI_BASE_URL="http://localhost:8000/v1"
export MODEL_NAME="nemotron-3.5-super-vl"
export EVAL_SUITE="hard"

python run_eval.py
```

### 3. Evaluating Dual-Process Architectures (System 1 + System 2)

Micro SWE-bench supports evaluating paired setups, where a fast heuristic model (e.g., Clef Flash System 1) handles triage and decision selection, while a code generation model (e.g., Qwen System 2) writes surgical edits:

```bash
python run_eval.py \
  --agent-config qwen-clef \
  --base-url "http://localhost:30000/v1" \
  --clef-url "http://0.0.0.0:8000/v1/systemone" \
  --suite standard
```

### 4. Useful Flags & Controls

* **Task Filtering**: Run specific tasks only: `--tasks click-suggest-possible-options-difflib`
* **Resume Interrupted Runs**: Automatically resume from where you left off: `--resume latest` (or `--resume runs/run_<id>.json`)
* **Sandbox Modes**:
  * `--no-bwrap`: Disables Bubblewrap containment (runs commands directly in worktree).
  * `--strict-bwrap`: Aborts if Bubblewrap is unavailable rather than falling back.
* **Turn Limits & Timeouts**: Customize `--max-turns 15` and `--timeout 180`.

---

## Comparing Runs & Benchmark Analytics

Micro SWE-bench includes `compare_evals.py` to analyze performance deltas, task outcome matrices, and System 1 cognitive bias rates across multiple evaluation runs.

```bash
# Compare the last 3 runs of two models automatically:
python compare_evals.py \
  --model-a deepseek-v4-flash \
  --model-b nemotron-3.5-super-vl \
  -n 3

# Compare specific run JSON files:
python compare_evals.py \
  --baseline runs/run_baseline.json \
  --paired runs/run_paired.json
```

The tool produces a structured comparison table:
- **Pass@1 Accuracy** (with per-task counts and delta)
- **Total Duration & Turn Count**
- **Token Spend & Efficiency**
- **Task-by-Task Outcome Matrix** (categorized into Improved, Regressed, Consistent Pass, Consistent Fail)
- **System 1 Cognitive Bias Diagnostics** (when evaluating paired decision models)

---

## Curated Benchmark Suites

Micro SWE-bench ships with 30 curated, verified tasks from `pallets/click`:

### Standard Suite (`--suite standard` — 20 Tasks)
Covers core command-line parsing, options, defaults, formatting, and shell autocompletion.
* Tasks: `click-synopsis-choice-double-brackets`, `click-flag-value-type-condition`, `click-style-copy-paste-errors`, `click-short-help-abbreviation`, `click-sentinel-copy-pickle`, `click-param-named-help`, `click-argument-param-collision-warning`, `click-style-color-validation`, `click-package-name-resolution`, `click-deprecated-label-formatting`, `click-fish-multiline-completion`, `click-parameter-source-eager-callbacks`, `click-choice-shell-completion-normalization`, `click-help-formatter-write-usage`, `click-show-defaults-flag-default-map`, `click-empty-string-default-option`, `click-command-name-suffix-stripping`, `click-param-type-info-dict-no-name`, `click-is-bool-flag-evaluation`, `click-progressbar-hidden-bars`.

### Hard Suite (`--suite hard` — 10 Tasks)
Covers multi-file architectural coordination, complex state machines, and resource lifecycles.
* Tasks:
  1. `click-nosuchcommand-fuzzy-suggestions` (multi-file: `core.py`, `parser.py`, `exceptions.py`, `__init__.py`)
  2. `click-nonflag-option-empty-value` (multi-file: `core.py`, `parser.py`)
  3. `click-suggest-possible-options-difflib` (`parser.py`)
  4. `click-decorator-optional-parentheses` (multi-file: `core.py`, `decorators.py`)
  5. `click-close-contexts-shell-completion` (multi-file: `core.py`, `shell_completion.py`)
  6. `click-zsh-completion-colons` (`shell_completion.py`)
  7. `click-fish-completion-quoted-parameters` (`shell_completion.py`)
  8. `click-flag-envvar-type-reconciliation` (multi-file: `core.py`, `types.py`)
  9. `click-powershell-shell-completion` (`shell_completion.py`)
  10. `click-gc-borrowed-stdout` (multi-file: `_termui_impl.py`, `utils.py`)

---

## Adapting Micro SWE-bench for Your Own Target Repository

You can easily adapt this harness to benchmark any Python library. Follow this step-by-step workflow:

### Step 1: Select a Target Library
Look for libraries that meet three criteria:
1. **Pure Python**: Avoid heavy C/Rust extensions that require slow compilation during worktree spins. Examples: `marshmallow`, `sqlparse`, `jinja2`, `requests`, `attrs`.
2. **Fast Test Suite**: Tests should execute in under 3 seconds with `pytest`.
3. **Clean PR Hygiene**: Historical pull requests should bundle the bugfix alongside a new regression test in `tests/`.

### Step 2: Clone into `repos/<target>` & Install Dependencies
Clone your target repo into `repos/` and install its dependencies in your shared `.venv`:

```bash
git clone https://github.com/marshmallow-code/marshmallow.git repos/marshmallow
uv pip install -e repos/marshmallow[dev]  # Install test dependencies once
```

### Step 3: Extract Evaluation Tasks with `task_loader.py`
Find a closed commit where a bug fix and regression test were added together. Run `task_loader.py` to extract the test patch and verify the task:

```bash
python task_loader.py \
  --repo repos/marshmallow \
  --commit <commit_sha> \
  --task-id "marshmallow-custom-field-validation" \
  --issue "Description of the bug to resolve"
```

`task_loader.py` automatically:
- Checks out `<commit>~1` as the base commit.
- Extracts `tests/` diffs into an isolated `test_patch`.
- Identifies modified test files to keep test runs fast.

### Step 4: Register Tasks in `run_eval.py`
Add your extracted tasks to a task list in `run_eval.py`:

```python
MARSHMALLOW_TASKS = [
    {
        "task_id": "marshmallow-custom-field-validation",
        "fix_commit": "a1b2c3d",
        "issue": "When validating nested custom fields...",
    },
]
```

Add your repository path and register the suite in `TASK_SUITES`:

```python
TASK_SUITES["marshmallow"] = MARSHMALLOW_TASKS
```

### Step 5: Verify with `--dry-run`
Test your new task suite to ensure all baseline tests fail cleanly before invoking models:

```bash
python run_eval.py --dry-run --suite marshmallow
```

---

## Evaluation Artifacts

Every benchmark run writes a timestamped record in `runs/run_<timestamp>_<id>.json` and mirrors to `runs/latest.json`.

Each file contains:
* **Configuration Metadata**: Timestamp, model identifier, base URL, suite, and sandbox mode.
* **Aggregate Metrics**: Pass@1, average turns, total token spend, and runtime.
* **Per-Task Diagnostics**: Generated git diff patch, tool call counts, bytes read/written, loop repetition counts, test output (stdout/stderr), and exact duration.
* **System 1 Cognitive Bias Reports**: When dual-process mode is active, logs detected anchoring, framing, overconfidence, and attribute substitution lapses.

---

## Further Reading & Development Log

For detailed technical rationales, hardware headroom analyses (VRAM & SGLang KV caching), empirical trial findings (Qwen + Clef Flash vs. Qwen Solo, DeepSeek V4 Flash vs. Nemotron 3.5 Super VL), and cognitive bias research, see:

* [**research/DEVLOG.md**](file:///home/leon/Developer/leonfeng/mini-swe-bench/research/DEVLOG.md): Full development log, engineering chronicles, and empirical studies.
* [**research/System 1 AI Biases.md**](file:///home/leon/Developer/leonfeng/mini-swe-bench/research/System%201%20AI%20Biases.md): Framework for auditing cognitive biases in fast decision models.
