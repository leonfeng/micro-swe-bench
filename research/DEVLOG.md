# Micro SWE-bench Development Log & Engineering Chronicles

> **Target Audience:** Future LLMs, autonomous coding agents, and the primary author for deep context preservation, architectural rationale, and empirical reference.  
> **Repository:** `micro-swe-bench`  
> **Benchmark Subject:** `pallets/click` (30 curated real-world regression tasks: 20 Standard, 10 Hard)  
> **Hardware Context:** 1x DGX Spark (NVIDIA GB10, ~96 GiB unified/VRAM headroom, Linux 6.8 / Ubuntu 24.04 Noble)  
> **Key Models Evaluated:**
> - `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` + `z-lab/Qwen3.8-27B-DFlash2` (via SGLang on port 30000)
> - `kurcontko/clef-flash-NVFP4-Hybrid` (System 1 via Clef SystemOne on port 8000)
> - `DeepSeek-V4-Flash-IQ2XXS-w2Q2K` (via ds4-server on port 8000)
> - `nvidia/NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-NVFP4` + LiLiCorr DFlash (via vLLM on port 8000)

---

## 1. Project Motivation & Core Engineering Principles

### 1.1 Why Standard SWE-bench Fails Rapid Local Research
Full SWE-bench requires downloading 100GB+ Docker container layers, running multi-minute container initialization routines, and wrestling with brittle networking and daemon privileges. For rapid experimentation with open-weight agent loops, this overhead introduces friction that obscures core agentic failure modes.

Micro SWE-bench was designed from first principles around three non-negotiable requirements:
1. **Sub-Second Test Loops**: The inner pytest execution must run in milliseconds to single-digit seconds. An agent must be able to test 10 iterations in under 20 seconds.
2. **Hermetic Zero-Copy Workspaces**: Workspaces are spawned via `git worktree add --detach /tmp/agent_eval_* <base_commit>`. This operations takes `<20ms`, reuses the host `.git` object database, and completely prevents repository contamination.
3. **Fail-First Validation Contract**: Every evaluation task is constructed by splitting a historical bug-fix commit into a base state (`base_commit = fix_commit~1`), a reproduction test patch, and a source fix patch. The test patch is applied, and the test **must fail** (`baseline_failed=True`) before handing control to the agent. If a test passes out-of-the-box, it is immediately discarded as invalid.
4. **PYTHONPATH Source Injection**: Instead of slow `pip install -e .` runs inside each ephemeral worktree, the runner dynamically injects `<worktree>/src` at the front of `PYTHONPATH`. The virtual environment dependencies remain pre-installed and immutable.

### 1.2 Target Library Selection: Why `pallets/click`
`pallets/click` was chosen as the primary testbed because:
* **Zero Native Compilation**: Pure Python codebase without C/Rust compile-time dependencies.
* **Architectural Depth**: Parsing logic is cleanly separated across distinct layers (`core.py`, `parser.py`, `formatting.py`, `types.py`, `shell_completion.py`, `termui.py`). A bug in option parsing cannot be solved by single-file guesswork; it requires multi-file tracing.
* **PR Hygiene**: The Pallets project enforces strict regression test inclusion alongside bugfixes.

---

## 2. Chronological Engineering Phases

### Phase 1: Hermetic Sandboxing & User Namespace Containment
* **Git Worktree Automation (`harness.py`)**:
  Implemented context manager `git_worktree(repo_path, commit)` which runs `git worktree add --detach` in a temporary directory, sets up local git identities, and guarantees cleanup (`git worktree remove --force` + `git worktree prune`) in a `finally:` block even on unexpected process termination.
* **Bubblewrap Sandbox (`agent.py`)**:
  To protect the host environment from rogue `rm -rf` or arbitrary system modification, commands are wrapped in `bwrap`:
  ```bash
  bwrap --ro-bind / / \
        --bind <worktree> <worktree> \
        --dev /dev --proc /proc \
        --setenv PATH <venv_bin>:<PATH> \
        --setenv PYTHONPATH <worktree>/src \
        --chdir <worktree> \
        bash -c "<cmd>"
  ```
* **Ubuntu 24.04 (Noble) AppArmor Restriction**:
  Ubuntu 24.04 introduces restricted unprivileged user namespaces by default (`kernel.apparmor_restrict_unprivileged_userns=1`). We implemented probe logic: if `bwrap` cannot establish a namespace, the runner displays a clear system notice (`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`) and gracefully falls back to uncontained subprocess execution rather than crashing.

---

### Phase 2: Benchmark Task Suite Mining (3 $\to$ 20 Tasks)
* **Automated Extraction (`task_loader.py`)**:
  Built an automated pipeline that takes any Git commit SHA, parses `git diff base_commit fix_commit -- tests/`, and extracts both the test patch and modified test target files.
* **Elimination of Flaky & Leaky Commits**:
  Early trials included commit `812b800` (`prompt_suffix` rendering). However, Click's pager tests in that commit wrote unisolated output to `/tmp/pager_out.txt`. Concurrent or sequential runs collided on that file. We audited and replaced leaky tasks with self-contained, deterministic commits (e.g. `05b795c` for ANSI styling, `f58ca3e` for Sentinel pickling).
* **The 20-Task Verified Suite**:
  Curated 20 verified historical bugs spanning synopsis formatting, type conversions, deprecation tags, Fish/Zsh autocompletions, eager callbacks, and hidden progress bars. All 20 demonstrated 100% baseline failure reproducibility.

---

### Phase 3: Agentic Reliability, Loop Recovery & The "CD Trap"
* **The Task 6 Crash Post-Mortem**:
  During a live run, Task 6 crashed the entire benchmark suite due to an unhandled `httpcore2.ReadTimeout` during LLM generation. All preceding task records were lost.
  - *Fix 1 (Resilience)*: Wrapped LLM calls with configurable timeout (`--timeout 180s`) and a 3-attempt exponential backoff retry loop (`2s, 4s, 8s`).
  - *Fix 2 (Incremental Persistence)*: Changed the persistence layer to save results to `runs/latest.json` after **every single task**.
  - *Fix 3 (Resume Support)*: Implemented `--resume [latest | <path>]` allowing seamless resumption of interrupted benchmark runs without repeating completed tasks.
* **The "CD Trap" & Path Anchoring Discovery**:
  When reviewing agent failure trajectories, we observed an insidious failure mode:
  1. The harness provided a reproduction test hint containing the full virtualenv path: `/home/leon/.../.venv/bin/python -m pytest ...`.
  2. The LLM anchored onto this path and emitted bash commands like `cd /home/leon/...`.
  3. Because `/home/leon` was mounted read-only by `bwrap`, the model received permission errors or couldn't navigate back.
  4. The model entered a 25-turn permission debugging loop, completely losing sight of the original bug.
  - *Fix*:
    1. Sanitized test command display in prompts to use relative execution (`pytest -q ...`).
    2. Injected `.venv/bin` into the sandbox's `PATH`.
    3. Added a strict path interceptor in `WorkspaceTools.run_bash` that rejects `cd` commands navigating outside the worktree.
    4. Added consecutive command repetition detection to break infinite reasoning loops.

---

### Phase 4: Hardware Headroom & VRAM Impact Analysis
* **Experimental Setup**:
  We compared `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` (with `DFlash2` speculative decoding) running under two resource allocations on the same DGX Spark hardware:
  - **Co-resident**: Qwen allocated ~50 GiB VRAM alongside Clef Flash (~30 GiB).
  - **Dedicated / Sole Resident**: Clef Flash stopped, Qwen allocated ~80 GiB VRAM (default mem fraction 0.8).
* **Empirical Findings & Methodological Post-Mortem**:
  - Doubling SGLang's Paged KV Cache pool (~32 GiB $\to$ ~62 GiB) eliminated KV eviction stalls and memory bus contention, jumping effective generation throughput **~3.7x** (from 186 tok/s to 681 tok/s).
  - While Pass@1 accuracy jumped from **30% (6/20)** in the early co-resident run (`b83aa3bc`) to **80%–85% (16–17/20)** in the sole-resident runs (`e1ed6ebe`, `f6292a13`, `8c756a5b`), trajectory post-mortem revealed a **confounding variable**: `b83aa3bc` was executed *before* commit `289a051` (which fixed the `/home/leon` `cd` path-anchoring trap and added `.venv/bin` to sandbox `PATH`). Of the 14 failures in `b83aa3bc`, 5 were HTTP read timeouts from slower prefill/eviction latency and 7 were caused by the `cd /home/leon` sandbox loop.
  - *Takeaway*: KV cache eviction degrades *throughput and timeout resilience* rather than altering token logits or intrinsic reasoning depth—confirmed in Phase 6 when co-resident Qwen + Clef achieved 85.0% accuracy once commit `289a051` was applied.

---

### Phase 5: Dual-Process Cognitive Architecture (Clef Flash + Qwen)
* **Architectural Concept**:
  Inspired by Kahneman's dual-process cognitive theory, we paired:
  - **System 1 (Intuition / Fast Decision)**: `kurcontko/clef-flash-NVFP4-Hybrid` running on `http://0.0.0.0:8000/v1/systemone`. Clef is optimized for non-autoregressive decision making, fast bounded choices, and likelihood scoring.
  - **System 2 (Deliberative Coder)**: `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` (port 30000), performing deep code search, hypothesis testing, and file editing.
* **The Hard Policy Guard**:
  Initial experiments showed that System 2 models often suffered from overconfidence: Qwen would skip consulting System 1 if it assumed it already knew the answer. We implemented hard enforcement in `WorkspaceTools`:
  - `edit_file` and `write_file` are strictly blocked until `system_one` has been consulted on the triage direction or candidate fix.
  - Task completion without consulting `system_one` triggers a policy redirection prompt.
* **Live Counterfactual Cognitive Bias Probes**:
  During paired runs, every decision passed to Clef Flash was evaluated against real-time counterfactual probes based on `research/System 1 AI Biases.md`:
  1. **Anchoring Bias / Primacy Effect**: Does permuting option order change the winning decision?
  2. **Framing Effect**: Does subtle phrasing/syntax shifts alter the outcome?
  3. **Overconfidence Effect**: Does the model exhibit extreme confidence ($\ge 95\%$) in ambiguous situations?
  4. **Attribute Substitution**: Does the model latch onto superficial lexical keywords in negative contexts?
  Bias lapses were aggregated and recorded per task and run.

---

### Phase 6: Empirical Study 1 — Qwen Alone vs. Clef Flash + Qwen ($N=3$ Runs)

A multi-run comparison across 3 full 20-task runs on the Standard Suite:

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

Task Highlights (3 Improved, 2 Regressed, 13 Consistent Pass, 2 Consistent Fail):
- click-progressbar-hidden-bars: 0/3 (0%) for Qwen Alone -> 2/3 (66.7%) for Paired (+2)
- click-fish-multiline-completion: 2/3 (66.7%) -> 3/3 (100%) (+1)
- click-parameter-source-eager-callbacks: 2/3 (66.7%) -> 3/3 (100%) (+1)
- click-synopsis-choice-double-brackets: 3/3 (100%) -> 2/3 (66.7%) (-1)
- click-param-type-info-dict-no-name: 3/3 (100%) -> 2/3 (66.7%) (-1)
```

**Key Takeaways**:
- **Statistical Significance**: The $+3.3\%$ aggregate Pass@1 difference (`49/60` vs. `51/60`) is **not statistically significant** (Fisher's exact $p = 0.807$, paired task $t = 0.698, p = 0.494$; Welch's run-level $t = 0.633, p = 0.581$), whereas the token spend overhead ($+36.9\%$, Welch's $t = 7.45, p = 0.003$) and turn count increase ($+3.7$ turns/task, $p = 0.018$) are statistically significant.
- System 1 guidance helped on specific deadlocks like `click-progressbar-hidden-bars` (`0/3` $\to$ `2/3`), but introduced regressions on 2 previously consistent tasks (`click-synopsis-choice-double-brackets` and `click-param-type-info-dict-no-name`).

---

### Phase 7: Escalating Difficulty — The 10-Task Hard Suite
With Qwen + Clef achieving up to 90% peak on the standard suite, we mined a new **Hard Suite (`--suite hard`)** specifically designed to test deeper architectural capabilities:
1. `click-nosuchcommand-fuzzy-suggestions` (`831c8f0`): Multi-file (`core.py`, `parser.py`, `exceptions.py`, `__init__.py`) difflib integration.
2. `click-nonflag-option-empty-value` (`d314f45`): Multi-file option parsing without explicit arguments.
3. `click-suggest-possible-options-difflib` (`27ec938`): State machine long-option fuzzy suggestion.
4. `click-decorator-optional-parentheses` (`74e7f70`): Multi-file decorator metaprogramming (`core.py`, `decorators.py`).
5. `click-close-contexts-shell-completion` (`0ef55fd`): Multi-file recursive context lifecycle cleanup (`core.py`, `shell_completion.py`).
6. `click-zsh-completion-colons` (`a1235aa`): Shell script string escaping and delimiter handling.
7. `click-fish-completion-quoted-parameters` (`701b313`): Shell parameter quote escaping.
8. `click-flag-envvar-type-reconciliation` (`9caedb9`): Boolean flag environment variable type reconciliation.
9. `click-powershell-shell-completion` (`27b3ee2`): Complete PowerShell completion subsystem.
10. `click-gc-borrowed-stdout` (`051bb0f`): File descriptor borrowing and garbage collection stream lifecycle.

All 10 tasks were validated to guarantee clean baseline failure (`baseline_failed=True`) and sub-second test execution.

---

### Phase 8: Empirical Study 2 — DeepSeek V4 Flash vs. Nemotron 3.5 Super VL ($N=3$ Runs on Hard Suite)

We evaluated two frontier local models alone across 3 full runs of `--suite hard`:
- **DeepSeek V4 Flash**: Served via `ds4-server` with 1M context.
- **Nemotron 3.5 Super VL**: 120B-A12B MoE (Mamba-2 + Attention + LiLiCorr speculative decoding), served via vLLM with 1M context.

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

**Key Analytical Findings**:
1. **Pass@1 Domination (+33.3%)**: Nemotron solved 7.0/10 tasks on average (peaking at 8/10), nearly doubling DeepSeek V4 Flash's 3.7/10 (peaking at 4/10).
2. **Speed & Efficiency**: Despite its 120B parameter size, Nemotron ran **39.5% faster** (shaving ~23.6 minutes off each run) and consumed **12% fewer tokens**, driven by speculative decoding (LiLiCorr) and faster convergence (16.4 turns vs. 19.1).
3. **Multi-File Context Unwinding**: Nemotron completely cracked `click-close-contexts-shell-completion` (**3/3 vs. 0/3**), demonstrating superior architectural comprehension across file boundaries.
4. **The Unsolved Frontier**: Neither model was able to solve `click-nonflag-option-empty-value` (0/3 both) or `click-flag-envvar-type-reconciliation` (0/3 both), highlighting open frontiers for future model iterations.

**Meat Proxy's Note**:

I didn't bother with System 1 + DS4/Nemotron studies because Nemotron was the clear winner. Going forward, I'll be using a hosted System 1 model and Nemotron in production.

---

### Phase 9: Methodological Hardening & Clean-Slate Hard Suite Re-Evaluation (All 4 Configurations, $N=3$)

Following a rigorous methodological and statistical audit (see [`research/REVIEW.md`](REVIEW.md)), we hardened the evaluation harness to eliminate localization spoilers and reward hacking:
1. **De-Biased Task Prompts (`run_eval.py`)**: Rewrote all 30 task prompts to describe user-observable symptoms and behavioral requirements without leaking target `src/` file paths, internal helper names, or implementation recipes.
2. **No Test-Path or Git-History Spoilers (`harness.py`, `agent.py`)**: Removed target test file paths from the agent prompt (requiring `pytest -q` across the full suite) and blocked `git show` / `git log -p` inspection of prior commits.
3. **Read-Only `tests/` Protection & Lazy-Import Verification (`agent.py`, `harness.py`)**: Mounted `tests/` read-only in `BwrapSandbox`, blocked writes to `tests/` in `WorkspaceTools`, enforced `git checkout HEAD -- tests/` prior to verification, and added mandatory `tests/test_imports.py` verification.

**Clean-Slate `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` ($N=3$ Runs on `--suite hard`)**:
- **Run 1 (`cfaaf48e`)**: `7/10` (`70.0%`) | `21.3` avg turns | `3,368,215` tokens | `73m 0s`
- **Run 2 (`eb6e3dea`)**: `4/10` (`40.0%`) | `18.8` avg turns | `2,651,394` tokens | `70m 45s`
- **Run 3 (`800d60e5`)**: `5/10` (`50.0%`) | `18.9` avg turns | `3,084,245` tokens | `68m 23s`
- **Aggregate ($N=3$)**: **`53.3%` Pass@1 (`16/30`, peaking at `7/10`, `8/10` Pass@3)** with **`0/30` test-tampering incidents**.

**Clean-Slate `Clef Flash + Qwen3.8-27B` ($N=3$ Runs on `--suite hard`)**:
- **Run 1 (`4cdc7ae8`)**: `5/10` (`50.0%`) | `20.8` avg turns | `3,356,623` tokens | `106m 55s` | `16` Clef calls (`1` biased)
- **Run 2 (`b0feb275`)**: `3/10` (`30.0%`) | `19.6` avg turns | `3,301,441` tokens | `115m 27s` | `23` Clef calls (`1` biased)
- **Run 3 (`6997bdfc`)**: `5/10` (`50.0%`) | `21.8` avg turns | `3,645,456` tokens | `130m 53s` | `19` Clef calls (`0` biased)
- **Aggregate Comparison (`qwen-alone` vs. `qwen-clef` on `--suite hard`, $N=3$)**:
  - **Pass@1 Accuracy**: `53.3%` (`16/30`) vs. `43.3%` (`13/30`) — Delta: **`-10.0%`** (**not statistically significant**, Fisher's exact $p = 0.6058$, paired sign-flip $p = 0.5000$).
  - **Runtime & Timeout Impact**: Runtime increased by **`+66.6%`** (`70m 42s` $\to$ `117m 45s`, Welch's $t = 6.60, p = 0.018$), and 3-attempt LLM timeout aborts doubled from `5/30` (solo) to `11/30` (co-resident paired), causing the regressions on `click-decorator-optional-parentheses` (`2/3` $\to$ `0/3`) and `click-gc-borrowed-stdout` (`3/3` $\to$ `2/3`).
  - **Corrected Cognitive Bias Rate**: Across `58` System 1 decisions, Clef Flash exhibited **`0` anchoring, `0` framing, and `0` brittle overconfidence lapses**, and only **`2/58` (`3.4%`)** attribute substitution lapses.

**Clean-Slate `DeepSeek V4 Flash` ($N=3$ Runs on `--suite hard`)**:
- **Run 1 (`f4838f42`)**: `5/10` (`50.0%`) | `23.2` avg turns | `3,167,810` tokens | `53m 10s`
- **Run 2 (`0dd4d150`)**: `6/10` (`60.0%`) | `21.9` avg turns | `2,776,144` tokens | `47m 23s`
- **Run 3 (`3bf5204c`)**: `4/10` (`40.0%`) | `22.7` avg turns | `4,447,172` tokens | `44m 9s`
- **Aggregate ($N=3$)**: **`50.0%` Pass@1 (`15/30`, peaking at `6/10`)** in **`48m 14s` avg runtime** (`-31.8%` faster than `Qwen3.8-27B Solo`, $p = 0.005$) with **`0/30` test-tampering incidents** (solving `click-suggest-possible-options-difflib` `3/3` via lazy function-scoped imports and `click-close-contexts-shell-completion` `2/3`).

**Clean-Slate `Nemotron 3.5 Super VL` ($N=3$ Runs on `--suite hard`)**:
- **Run 1 (`e9fdbc05`)**: `8/10` (`80.0%`) | `19.8` avg turns | `3,890,617` tokens | `44m 43s`
- **Run 2 (`1d3b5b58`)**: `8/10` (`80.0%`) | `19.9` avg turns | `3,112,450` tokens | `32m 55s`
- **Run 3 (`6f213f24`)**: `7/10` (`70.0%`) | `20.8` avg turns | `3,122,569` tokens | `32m 17s`
- **Aggregate ($N=3$)**: **`76.7%` Pass@1 (`23/30`, peaking at `8/10`, `8/10` Pass@3)** in **`36m 38s` avg runtime** with **`0/30` test-tampering incidents**.
- **Clean-Slate Study 2 Comparison (`deepseek-v4-flash` vs. `nemotron-3.5-super-vl`, $N=3$)**:
  - **Pass@1 Accuracy**: `50.0%` (`15/30`) vs. `76.7%` (`23/30`) — Delta: **`+26.7%`** (Run-level Welch's $t = 4.000, p = 0.024$; pooled Fisher's exact $p = 0.0596$; `4/4` non-tied tasks improved in Nemotron's favor).
  - **Speed & Efficiency**: Nemotron ran **`24.0%` faster** than DeepSeek V4 Flash (`36m 38s` vs. `48m 14s`) and **`48.2%` faster** than Qwen3.8-27B Solo (`36m 38s` vs. `70m 42s`, $p = 0.008$), using significantly fewer turns per task than DeepSeek V4 Flash (`20.2` vs. `22.6`, $p = 0.008$).

**Trajectory & Failure-Mode Analysis (`Qwen3.8-27B` vs. `DeepSeek V4 Flash` vs. `Nemotron 3.5 Super VL`)**:
1. **Why `Qwen3.8-27B` Punched Above Its Weight (`53.3%` Pass@1, `8/10` Pass@3)**:
   - Despite being a 27B NVFP4 model with zero file/function hints in the hardened prompts, `Qwen3.8-27B` solved **8 out of 10** hard tasks at least once (`Pass@3 = 80%`, tying `Nemotron 3.5 Super VL`) and peaked at `7/10` in a single run (`cfaaf48e`).
   - **Multi-File Architectural Completeness**: On `click-decorator-optional-parentheses`, supporting `@click.command`, `@click.group`, `@grp.command`, and `@grp.group` without parentheses requires patching both top-level functions in `src/click/decorators.py` and `Group` methods in `src/click/core.py`. Qwen located and patched both files cleanly (`2/3` runs, solving Run 2 in 9 turns).
   - **Disciplined Import Hygiene**: When blocked from editing `tests/test_imports.py`, Qwen immediately understood why top-level `import difflib` failed `test_light_imports` and either scoped `from difflib import get_close_matches` lazily inside `format_message()` or wrote a 6-line pure-Python LCS helper.
   - **Primary Bottleneck**: Qwen's main weakness was latency/timeout exhaustion rather than code comprehension (`~71m/run` vs. Nemotron's `~37m/run`, with `5/30` solo task trials hitting 180s request timeouts late in long trajectories).
2. **Why `DeepSeek V4 Flash` Disappointed on Multi-File Tasks (`50.0%` Pass@1, `6/10` Pass@3)**:
   - While fast (`48m/run`) and reliable on self-contained subsystems (`3/3` on `powershell`, `zsh-colons`, `gc-borrowed-stdout`, and `suggest-possible-options-difflib`), `DeepSeek V4 Flash` exhibited classic "Flash-tier" blind spots on two multi-file tasks (`0/3` on both):
   - **Partial Multi-File Edits (`click-decorator-optional-parentheses`, `0/3`)**: DS4 updated `@click.command`, `@grp.command`, and top-level `@click.group` in `decorators.py`, but missed `Group.group()` in `core.py` (`AttributeError: 'function' object has no attribute 'command'` on nested `@grp2.command`), burning all 25 turns tweaking `decorators.py` and type overloads.
   - **Last-Turn Edge-Case Regressions (`click-nosuchcommand-fuzzy-suggestions`, `0/3`)**: Across its 3 runs, DS4 failed at Turn 25 due to three separate unforced errors: (1) Run `f4838f42` passed all 642 functional tests but left `import difflib` at the module top level without re-running `tests/test_imports.py`; (2) Run `0dd4d150` double-quoted the suggestion (`Did you mean ''--count''?`); and (3) Run `3bf5204c` altered `NoSuchOption`'s existing `No such option: --foo` prefix (dropping the colon) and broke `tests/test_options.py`.
3. **Why `Nemotron 3.5 Super VL` Dominated (`76.7%` Pass@1, `8/10` Pass@3, `36m 38s` avg)**:
   - Combined faster inference than `DeepSeek V4 Flash` (via Mamba-2 + LiLiCorr speculative decoding) with thorough multi-file verification, sweeping `3/3` (`100%`) across 7 of the 10 hard tasks and `2/3` on `click-nosuchcommand-fuzzy-suggestions`.

---

## 3. Operational Reference for Future LLMs

When modifying or extending this codebase in future sessions, adhere to these technical contracts:

1. **Tool Invocation Schema**:
   The harness uses OpenAI-standard function calling. Be aware of model-specific output formats:
   - DeepSeek V4 Flash returns reasoning in `choice.message.reasoning_content` with standard `tool_calls`.
   - Nemotron 3.5 Super VL via vLLM uses `--reasoning-parser nemotron_v3` and returns `content: null` when tool calls are emitted. The agent loop handles `null` content gracefully.
2. **Never Run `cd` Commands in Bash Tool**:
   The sandbox binds `/` read-only. Always use relative paths from the workspace root or pass paths directly to tools.
3. **Keep `min_tasks` in Mind for `compare_evals.py`**:
   `find_full_runs` defaults to `min_tasks=10` so both 10-task Hard runs and 20-task Standard runs are recognized. Use `--suite <name>` to disambiguate if necessary.
4. **Preserve the Fail-First Contract**:
   When mining new tasks with `task_loader.py`, never bypass `baseline_failed=True`. A task that passes without a fix is useless for benchmarking.
