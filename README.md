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
├── agent.py             # LLM tool loop (read_file, write_file, run_bash) + bwrap sandbox
├── task_loader.py       # Extracts tasks from Git commits (separates test vs src diffs)
├── run_eval.py          # Benchmark suite runner, scoring engine, and reporting
├── repos/
│   └── click/           # Local clone of pallets/click (gitignored)
└── runs/                # Timestamped JSON benchmark results (gitignored)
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

---

## Curated Benchmark Tasks

The harness ships with real historical bug-fix PRs from `pallets/click`:

1. `click-synopsis-choice-double-brackets` (`762c97e`): Fix double square brackets `[[a|b|c]]...` in usage synopsis for optional arguments whose type already brackets its metavar.
2. `click-flag-value-type-condition` (`4fd2fea`): Fix condition where `flag_value` is not properly assigned when `is_flag=True` and an explicit `type` is provided.
3. `click-empty-prompt-suffix-rendering` (`812b800`): Fix output rendering when `click.prompt` or `click.confirm` is called with `prompt_suffix=""`.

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