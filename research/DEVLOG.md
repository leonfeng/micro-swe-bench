# Mini SWE-bench Development Log (v1)

> **Repository:** `mini-swe-bench`  
> **Evaluation Target:** `pallets/click` (20 verified real-world bug-fix tasks)  
> **Inference Engine:** SGLang (`RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` + `z-lab/Qwen3.8-27B-DFlash2`)  
> **Decision Model:** vLLM (`kurcontko/clef-flash-NVFP4-Hybrid` via Clef SystemOne)  
> **Milestone:** Release `v1`

---

## 1. Project Overview & Architectural Vision

Mini SWE-bench is a lightweight, sub-second, hermetic evaluation harness for local LLMs solving real-world software engineering benchmarks without requiring heavy Docker daemon overhead. 

The evaluation suite operates on the following core principles:
1. **Sub-second hermetic workspaces**: Using detached `git worktree` directories created dynamically under `/tmp/agent_eval_*`.
2. **OS-level sandbox containment**: Linux Bubblewrap (`bwrap`) ensures processes cannot mutate the host filesystem or escape workspace boundaries.
3. **Rigorous verification contract**: Every task extracts a historical bug-fix commit (`base_commit = fix_commit~1`) and author reproduction test patch. The reproduction test **must fail** at baseline (`FAILED (OK)`) before handing control to the agent, eliminating vacuous tests and false positives.
4. **Dual-process cognitive architecture (System 1 + System 2)**: Pairing fast, non-autoregressive decision models (Clef Flash) with deliberate, multi-turn reasoning models (Qwen).

---

## 2. Milestone Chronology

### Phase 1: Environment Setup & Hermetic Sandboxing
- **Repository Preparation**: Cloned `pallets/click` into `repos/click` as a local reference mirror.
- **Git Worktree Isolation (`harness.py`)**: Designed `make_worktree()` and `cleanup_worktree()` to spin up independent worktrees in `<20ms`, avoiding costly full clones.
- **Bubblewrap Sandbox (`agent.py`)**: Implemented `BwrapSandbox` binding `/` read-only (`--ro-bind / /`) and the isolated worktree read-write (`--bind worktree worktree`), with `--dev /dev`, `--proc /proc`, and chdir containment.
- **AppArmor Compatibility**: Handled Ubuntu 24.04 unprivileged user namespace restrictions (`kernel.apparmor_restrict_unprivileged_userns = 0`) with graceful direct fallback and diagnostic warnings.

### Phase 2: Benchmark Task Suite Construction (3 -> 20 Tasks)
- **Author-Test Extraction (`task_loader.py`)**: Implemented automated test extraction from git commit history, isolating `tests/` diffs while checking out the unpatched base commit.
- **Flaky Task Audit**: Identified and replaced flaky tasks (e.g. `812b800` leaked state into unisolated `/tmp/pager_out.txt`) with deterministic, isolated commits (e.g. `05b795c` `click-style-copy-paste-errors`).
- **20-Task Verified Suite**: Curated 20 verified real-world Click bugfix tasks spanning parameter parsing, shell completion, ANSI styling, formatting, and object serialization. Verified that 100% of tasks cleanly fail at baseline.

### Phase 3: Reliability, Timeout Handling & Path Anchoring Resolution
- **Investigation of Task 6 Crash**: Discovered unhandled `httpcore2.ReadTimeout` during LLM generation. In early versions, failure on a single task crashed the entire process, losing all preceding task records.
- **Resilience Engineering**:
  - Added configurable timeout (`--timeout 180s`) and 3-attempt exponential backoff retry (`2s, 4s, 8s`) on `APITimeoutError` / `APIConnectionError`.
  - Added per-task exception containment: an unexpected error marks the task as failed/errored and continues the suite.
  - Implemented incremental persistence: results are written to `runs/latest.json` after **every single task**.
  - Added `--resume [latest | <path>]` to seamlessly resume interrupted benchmarks without re-evaluating completed tasks.
- **Path Anchoring & "CD Trap" Elimination**:
  - Found that models anchored onto absolute host paths (`/home/leon/.../.venv/bin/python`) in reproduction commands, leading to `cd /home/leon/...` into read-only mounts and looping for 25 turns in permission debugging death spirals.
  - Sanitized reproduction commands in prompts to relative paths (`pytest -q ...`).
  - Injected venv binaries into `PATH` inside `bwrap`.
  - Added a strict `cd` interceptor in `WorkspaceTools.run_bash` rejecting directory changes outside the worktree.
  - Added consecutive command repetition detection to break infinite reasoning loops.

### Phase 4: Hardware Headroom & VRAM Impact Analysis
- **Contention vs Dedicated VRAM**:
  - Evaluated Qwen co-resident with Clef Flash (50 GiB allocated to Qwen) vs. sole resident (80 GiB allocated to Qwen).
  - Doubling SGLang's Paged KV Cache pool (~32 GiB $\to$ ~62 GiB) and removing memory bus contention increased effective end-to-end throughput by **~3.7x (186 tok/s $\to$ 681 tok/s)** and eliminated context eviction timeouts.
  - Pass@1 accuracy jumped from 30% (6/20) to **80%–85% (16–17/20)**.

### Phase 5: Dual-Process Architecture (Clef Flash + Qwen)
- **Clef Flash Client (`clef.py`)**: Built client for Clef Flash on `http://0.0.0.0:8000/v1/systemone` supporting `choice`, `noul`, and `score` decision schemas.
- **`system_one` Tool Integration**: Equipped Qwen with `system_one` for bounded triage, candidate fix strategy selection, and completion verification.
- **Mandatory Decision Enforcement**:
  - Integrated `SYSTEM_PROMPT_CLEF` defining Qwen as System 2 and Clef Flash as System 1.
  - Added a hard tool-level guard blocking `edit_file` / `write_file` if Clef Flash was not consulted prior to code modification.
  - Added completion verification guard preventing termination without consulting Clef Flash.
- **Live Cognitive Bias Probes**:
  - Implemented counterfactual diagnostic probes based on `research/System 1 AI Biases.md`:
    - **Anchoring Bias / Primacy Effect**: Evaluates whether permuting option order in `criteria` flips the winning decision.
    - **Framing Effect**: Tests sensitivity to surface syntax/casing shifts.
    - **Overconfidence Effect**: Detects extreme confidence ($\ge 95\%$) on multi-option schemas.
    - **Attribute Substitution**: Flags choices matching superficial lexical tokens in state that appear in negative/negated contexts.
  - Aggregates bias counts and lapse rates per task and across the benchmark run.

### Phase 6: Multi-Run Benchmark Analytics (`compare_evals.py`)
- Created comparison CLI supporting automated run grouping, classification (`qwen-alone` vs `qwen-clef`), and selection of the last $N$ full runs (`-n 3`).
- Generates side-by-side executive metrics, cognitive bias breakdown, and task-by-task resolution ratio matrices (`k/N`).

---

## 3. Empirical Findings: Qwen Alone vs. Clef Flash + Qwen (N=3 Runs)

A multi-run comparison across 3 full 20-task runs of **Qwen Alone** vs. 3 full 20-task runs of **Clef Flash + Qwen** produced the following results:

```
========================================================================================
CONFIGURATION COMPARISON: Qwen Alone (N=3) vs. Clef Flash + Qwen (N=3)
========================================================================================
Metric                         | Qwen Alone (N=3)       | Clef Flash + Qwen (N=3) | Delta       
----------------------------------------------------------------------------------------
Pass@1 Accuracy                |  81.7% (16.3/20)       |  85.0% (17.0/20)       | +3.3%       
Total Benchmark Runtime        | 99m 57.4s              | 133m 18.9s             | +33.4%      
Average Turns / Task           | 15.8                   | 19.5                   | +3.7        
Total Token Spend              | 4,174,263              | 5,715,822              | +36.9%      
========================================================================================

========================================================================================
CLEF FLASH (SYSTEM 1) COGNITIVE BIAS REPORT
========================================================================================
Total System 1 Decisions: 248
Total Cognitive Biases Detected: 24 (Lapse Rate: 9.7%)
----------------------------------------------------------------------------------------
  • Anchoring Bias / Primacy Effect (Option order sensitivity): 4
  • Framing Effect (Surface wording / format sensitivity)     : 5
  • Overconfidence Effect (Extreme confidence on uncertainty) : 9
  • Attribute Substitution (Superficial lexical matching)     : 6
========================================================================================
```

### Key Analytical Takeaways
1. **Accuracy Gain**: Pairing Clef Flash with Qwen boosted average Pass@1 from **81.7% to 85.0% (+3.3%)**, achieving up to **90.0% (18/20)** on peak runs.
2. **Breakthrough on Hard Tasks**: The challenging task `click-progressbar-hidden-bars` was **never resolved by Qwen alone (0/3 runs)**, but was resolved in **2 out of 3 runs (66.7%)** when paired with Clef Flash.
3. **Calibrated Decision Making**: Clef Flash demonstrated high decision consistency, exhibiting cognitive bias lapses in only **9.7% of decisions** across 248 live inquiries. Overconfidence was the most frequent lapse (9 occurrences), followed by attribute substitution (6 occurrences).

---

---

## 4. Empirical Findings: DeepSeek V4 Flash vs. Nemotron 3.5 Super VL (N=3 Runs on Hard Suite)

A multi-run comparative evaluation across 3 full 10-task runs of **DeepSeek V4 Flash** vs. 3 full 10-task runs of **Nemotron 3.5 Super VL** on `--suite hard` (`python compare_evals.py --model-a deepseek-v4-flash --model-b nemotron-3.5-super-vl -n 3`) produced the following benchmark results:

```
========================================================================================
CONFIGURATION COMPARISON: deepseek-v4-flash (N=3) vs. nemotron-3.5-super-vl (N=3)
========================================================================================
Metric                         | deepseek-v4-flash (N=3) | nemotron-3.5-super-vl (N=3) | Delta       
----------------------------------------------------------------------------------------
Pass@1 Accuracy                |  36.7% (3.7/10)        |  70.0% (7.0/10)        | +33.3%      
Total Benchmark Runtime        | 59m 47.0s              | 36m 11.1s              | -39.5%      
Average Turns / Task           | 19.1                   | 16.4                   | -2.7        
Total Token Spend              | 4,350,066              | 3,828,268              | -12.0%      
========================================================================================

========================================================================================
TASK-BY-TASK OUTCOME MATRIX
========================================================================================
Task ID                                    | deepseek-v4-flash (N=3) | nemotron-3.5-super-vl (N=3) | Impact      
----------------------------------------------------------------------------------------
click-nosuchcommand-fuzzy-suggestions      | 1/3 (240s)       | 1/3 (139s)         | SAME        
click-nonflag-option-empty-value           | 0/3 (423s)       | 0/3 (423s)         | CONSISTENT (FAIL)
click-suggest-possible-options-difflib     | 3/3 (152s)       | 3/3 (72s)          | CONSISTENT (PASS)
click-decorator-optional-parentheses       | 1/3 (431s)       | 3/3 (124s)         | IMPROVED (+2)
click-close-contexts-shell-completion      | 0/3 (488s)       | 3/3 (141s)         | IMPROVED (+3)
click-zsh-completion-colons                | 1/3 (367s)       | 3/3 (180s)         | IMPROVED (+2)
click-fish-completion-quoted-parameters    | 0/3 (358s)       | 2/3 (482s)         | IMPROVED (+2)
click-flag-envvar-type-reconciliation      | 0/3 (558s)       | 0/3 (251s)         | CONSISTENT (FAIL)
click-powershell-shell-completion          | 3/3 (269s)       | 3/3 (165s)         | CONSISTENT (PASS)
click-gc-borrowed-stdout                   | 2/3 (300s)       | 3/3 (196s)         | IMPROVED (+1)
========================================================================================
Summary: 5 Improved (+), 2 Consistent Pass, 2 Consistent Fail, 1 Same Partial.
========================================================================================
```

### Key Analytical Takeaways
1. **Pass@1 Superiority**: Nemotron 3.5 Super VL achieved an average Pass@1 of **70.0% (7.0/10)** across 3 full runs, nearly doubling DeepSeek V4 Flash's **36.7% (3.7/10)** (+33.3% absolute delta).
2. **Execution Efficiency**: Despite being a 120B model (A12B active MoE with Mamba-2 + LiLiCorr speculative decoding), Nemotron completed runs **39.5% faster** (36m 11s vs. 59m 47s, saving ~23.5 minutes per benchmark run) while using **12.0% fewer tokens**.
3. **Multi-File Abstraction Unlocking**: Nemotron resolved `click-close-contexts-shell-completion` in **3 out of 3 runs (100%)**, an architectural context-lifecycle issue that DeepSeek V4 Flash failed in all 3 runs (0/3). It also achieved **3/3** on `click-decorator-optional-parentheses` and `click-zsh-completion-colons`.

---

## 5. Repository Structure at v1.1

```text
mini-swe-bench/
├── agent.py                 # Dual-process agent loop, tools, and bwrap sandbox
├── clef.py                  # Clef Flash SystemOne client and counterfactual bias probes
├── compare_evals.py         # Multi-run comparison CLI (-n flag, model queries, delta matrix)
├── harness.py               # Git worktree management, test execution & evaluation
├── run_eval.py              # CLI evaluation harness (--suite hard/standard/all, resume)
├── task_loader.py           # Git commit test patch extractor
├── repos/                   # Reference repository clones (pallets/click)
├── runs/                    # Timestamped JSON evaluation logs and latest.json
└── research/
    ├── BRIEF.md             # Initial project transcript and design notes
    ├── DEVLOG.md            # Comprehensive project log (this document)
    └── System 1 AI Biases.md# Research paper on decision model cognitive biases
```
