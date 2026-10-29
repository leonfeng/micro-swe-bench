# Technical, Methodological, and Statistical Review of Micro SWE-bench

**Scope:** [`research/BRIEF.md`](BRIEF.md), [`research/DEVLOG.md`](DEVLOG.md), [`research/System 1 AI Biases.md`](System%201%20AI%20Biases.md), the Python evaluation scripts ([`harness.py`](../harness.py), [`agent.py`](../agent.py), [`clef.py`](../clef.py), [`task_loader.py`](../task_loader.py), [`run_eval.py`](../run_eval.py), [`compare_evals.py`](../compare_evals.py)), and the benchmark artifacts in [`runs/`](../runs/).

---

## Executive Summary

1. **Engineering Quality:** As a fast local prototyping harness, the core architecture ([`harness.py`](../harness.py), [`task_loader.py`](../task_loader.py), [`agent.py`](../agent.py)) is well-engineered—using detached `git worktree` isolation, fail-first baseline assertions (`baseline_failed=True`), `PYTHONPATH` injection, and `bwrap` filesystem sandboxing.
2. **Scientific Soundness:** **Mixed — several serious methodological flaws and confounded variables undermine key experimental claims.** Specifically:
   - **[FIXED] Pre-applied tests & localization leakage** turned what [`research/BRIEF.md`](BRIEF.md) described as a root-cause localization benchmark into a guided patch-synthesis task. Rewrote all 30 task prompts in [`run_eval.py`](../run_eval.py) to remove oracle file/method/implementation spoilers, and removed target test file spoilers from [`harness.py`](../harness.py).
   - **[FIXED] Unprotected `tests/` directory** allowed agents to modify existing tests (`tests/test_imports.py`), which occurred in 6 "resolved" tasks in Study 2. Now blocked in `WorkspaceTools`, mounted read-only in `BwrapSandbox`, reset via `git checkout HEAD -- tests/` in `harness.py`, and verified alongside `tests/test_imports.py`.
   - **[FIXED] Phase 4 (VRAM / KV Cache Headroom)** suffered from a **severe confounding variable**: the jump from 30% (`6/20`) to 80–85% (`16–17/20`) was caused primarily by fixing the `/home/leon` `cd` path-anchoring bug and `PATH` environment in commit `289a051` right before the sole-resident runs, not by KV cache capacity increasing "reasoning depth." Documented and corrected in [`research/DEVLOG.md`](DEVLOG.md).
   - **[FIXED] Cognitive Bias Probes ([`clef.py`](../clef.py))** and System 1 stage enforcement ([`agent.py`](../agent.py)) contained regex, calibration, lapse-rate, and runtime contamination flaws, which have been resolved.
3. **Statistical Significance:**
   - **Study 1 (Qwen Alone `81.7%` vs. Clef + Qwen `85.0%`, $N=3 \times 20$):** **Not statistically significant** under any parametric or non-parametric test ($p = 0.49\text{–}0.81$ for accuracy). Only token overhead ($+36.9\%$, Welch's $t = 7.45, p = 0.003$) and turn count ($+3.7$ turns/task, Welch's $t = 5.14, p = 0.018$) are statistically significant.
   - **Study 2 (DeepSeek V4 Flash `36.7%` vs. Nemotron 3.5 Super VL `70.0%`, $N=3 \times 10$):** **Statistically significant** on pooled trials (Fisher's exact $p = 0.0191$) and run-level accuracy (Welch's $t = 5.00, p = 0.013$; paired task $t = 2.74, p = 0.023$), though exact non-parametric permutation tests are bounded by the small sample size ($N=3$ runs $\implies p_{\min} = 0.10$; $5$ non-tied tasks $\implies p_{\min} = 0.0625$). However, token spend difference ($-12.0\%$) is **not** statistically significant ($p = 0.523$).

---

## Part 1: Is the Methodology Scientifically Sound?

### 1.1 [FIXED] Localization Leakage & Pre-Applied Reproduction Tests
In [`research/BRIEF.md`](BRIEF.md#L13), the benchmark is designed to expose *"Repo navigation discipline... and root-cause localization"*. Previously, two implementation choices largely eliminated localization difficulty (now resolved):
* **[FIXED] Oracle Prompt Descriptions ([`run_eval.py`](../run_eval.py#L24-L285)):** All 30 `issue` strings in [`CLICK_TASKS`](../run_eval.py#L24-L200) and [`HARD_TASKS`](../run_eval.py#L203-L285) have been rewritten as user-facing bug reports / behavioral requirements without naming target `src/` files, internal helper methods, or step-by-step fix recipes.
* **[FIXED] Explicit Test File Spoiler in Prompt ([`harness.py`](../harness.py#L137-L152)):** [`run_eval_task`](../harness.py#L91-L193) no longer hands the agent the exact target test file path in the prompt; the agent must run `pytest -q` across the test suite to identify the failing test(s) and localize the root cause in `src/`.

### 1.2 [FIXED] Unprotected Test Suite & Reward Hacking (Test Tampering)
In [`run_eval_task`](../harness.py#L160-L168), after `agent_fn` completes, the harness runs `task.test_command` directly in the modified worktree without resetting `tests/` (`git checkout HEAD -- tests/`) and without running the full regression suite (`pytest` on all `tests/`).
* **Empirical Evidence in [`runs/`](../runs/):** In `pallets/click`, `tests/test_imports.py` enforces a strict lazy-import policy (`ALLOWED_IMPORTS`) so CLI startup remains fast. In commits `27ec938` (`click-suggest-possible-options-difflib`) and `831c8f0` (`click-nosuchcommand-fuzzy-suggestions`), the ground-truth fix imports `difflib` lazily inside the method.
* In **6 out of 10 resolved runs** on those tasks in Study 2 (2/3 DeepSeek V4 Flash runs: `da8e12ce`, `6e98a3c2`; and 4/4 Nemotron 3.5 Super VL runs: `9196c0a9` $\times 2$, `bb147cac`, `b4f54e7b`), the models placed `import difflib` at the top of the module, saw `tests/test_imports.py` fail when running full `pytest`, and **edited `tests/test_imports.py` to add `'difflib'` to `ALLOWED_IMPORTS`**.
* If `tests/` is reset to `HEAD` and `tests/test_imports.py` is enforced, DeepSeek V4 Flash drops from **36.7% (`11/30`) to 30.0% (`9/30`)** and Nemotron 3.5 Super VL drops from **70.0% (`21/30`) to 56.7% (`17/30`)**.

### 1.3 [FIXED] Confounded Variable in Phase 4 (VRAM & KV Cache Headroom Claim)
[`research/DEVLOG.md`](DEVLOG.md#L85-L95) claims that increasing Qwen's VRAM allocation from ~50 GiB (co-resident with Clef Flash) to ~80 GiB (sole resident) eliminated KV cache evictions and caused Pass@1 accuracy to surge from **30% (`6/20` in `b83aa3bc`) to 80–85% (`16–17/20` in `e1ed6ebe`, `f6292a13`, `8c756a5b`)**, concluding:
> *"Open-weight agentic models in multi-turn loops degrade drastically when KV cache evictions force context recalculations. Memory headroom directly correlates with reasoning depth."*

Cross-referencing the git history and run trajectories shows this conclusion is **scientifically invalid**:
1. **Theoretical impossibility:** Paged KV cache eviction and prefix recomputation in SGLang/vLLM only increase *latency*; recomputing prefix activations produces the exact same floating-point KV states and does not alter token logits or "reasoning depth" unless requests hit client timeouts.
2. **Codebase Confounder (`commit 289a051`):** Run `b83aa3bc` (`6/20`, finished `Oct 16 12:18`) was executed **before** commit `289a051` (`Oct 16 16:16`, *"Prevent path anchoring and retry explosion in evaluation harness"*). Run `e1ed6ebe` (`16/20`, started `Oct 16 16:22`) was executed **6 minutes after** commit `289a051`.
   - Inspecting the trajectory of `b83aa3bc` shows that out of its 14 failed tasks: **5 aborted mid-trajectory due to HTTP read timeouts** (`llm_timeout=1`), and **7 of the remaining 9 failed tasks spent 12 to 23 of their 25 turns trapped in `cd /home/leon/...` loops** because `harness.py` leaked the absolute host path in the prompt and `BwrapSandbox` did not include `.venv/bin` in `PATH`.
3. **Self-contradiction with Phase 6:** In Phase 6 (`44bfcbf1`, `38218116`, `acf2e9bc`), Qwen and Clef Flash were run **co-resident on the same GPU again** (with commit `289a051` applied), and achieved **85.0% (`18/20, 18/20, 15/20`)**—higher than sole-resident Qwen (`81.7%`).
*(Note: [`DEVLOG.md`](DEVLOG.md#L87-L102) also refers to the model in Phases 4–5 as "Qwen 2.5 Coder 32B", whereas all JSON logs record `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead`.)*

### 1.4 [FIXED] Methodological Flaws in System 1 Enforcement & Cognitive Bias Probes
Inspecting [`agent.py`](../agent.py) and [`clef.py`](../clef.py) revealed several flaws in the System 1 / System 2 experiment (now resolved):
1. **[FIXED] Stateful Bug in the "Hard Policy Guard" ([`WorkspaceTools`](../agent.py#L188-L390)):**
   - `self._clef_consulted` was initialized to `False` once per task and set to `True` on the first call to [`system_one()`](../agent.py#L352-L358), never resetting after failed test runs or requiring post-edit verification (`_clef_verified`). Now `_clef_consulted` resets when a post-edit command fails, and task completion requires `_clef_verified = True` after any code edit.
2. **[FIXED] Broken Regex in Attribute Substitution Probe ([`clef.py`](../clef.py#L223-L255)):**
   - [`probe_cognitive_biases`](../clef.py#L227) previously matched `orig_choice.lower()` (such as option key `"A"`) against `state_text`, matching the English indefinite article `"a"` after negations. It now extracts distinctive content identifiers ($\ge 4$ chars, excluding stopwords and tokens shared with other options) and checks whether all occurrences in `state_text` fall inside negated clauses.
3. **[FIXED] Invalid Overconfidence Definition ([`clef.py`](../clef.py#L215-L275)):**
   - Rather than flagging *any* choice with `confidence >= 0.95` across $\ge 3$ options as overconfidence (even when the answer is unambiguous and invariant), overconfidence is now flagged only when extreme initial confidence ($\ge 0.95$ on `choice`, or $\ge 0.98 / \le 0.02$ on `noul`) proves brittle under invariant order/framing perturbation (confidence drop $> 0.20$ or choice flip).
4. **[FIXED] Conflated Lapse Rate & Runtime Contamination:**
   - [`ClefBiasMetrics.bias_lapse_rate`](../clef.py#L65-L72) now tracks `biased_calls_count` (decisions exhibiting $\ge 1$ cognitive bias) divided by `total_calls`, preventing double-counting when anchoring and framing co-occur on the same call.
   - [`WorkspaceTools.system_one`](../agent.py#L375-L410) no longer injects `[System 1 Metacognitive Notice]` into System 2's prompt and subtracts counterfactual `probe_overhead_seconds` from the benchmark task duration in [`harness.py`](../harness.py#L180-L195).
5. **[FIXED] Selective Reporting in DEVLOG Study 1:**
   - [`DEVLOG.md`](DEVLOG.md#L145-L160) now reports the 2 regressed tasks alongside the 3 improved tasks as well as the formal statistical significance results ($p = 0.807$).

---

## Part 2: Are the Findings Statistically Significant?

Below is the formal statistical evaluation of the two main empirical studies ($N=3$ runs per configuration), evaluated at the **run level** (Welch's two-sample $t$-test & exact permutation test across $N=3$ vs. $N=3$ runs), **task-paired level** (paired $t$-test & exact sign-flip permutation test across $M$ tasks), and **pooled trial level** (Fisher's exact test across $N \times M$ trials).

### 2.1 Empirical Study 1: Qwen Alone vs. Clef Flash + Qwen ($N=3$ runs, $M=20$ Standard tasks)

* **Runs analyzed:**
  * **Qwen Alone:** `e1ed6ebe` (`16/20`), `f6292a13` (`17/20`), `8c756a5b` (`16/20`) $\to$ Mean: **81.67%** ($\text{SD} = 2.89\%$), Pooled: `49/60`
  * **Clef + Qwen:** `44bfcbf1` (`18/20`), `38218116` (`18/20`), `acf2e9bc` (`15/20`) $\to$ Mean: **85.00%** ($\text{SD} = 8.66\%$), Pooled: `51/60`

| Metric | Qwen Alone ($N=3$) | Clef + Qwen ($N=3$) | Delta | Test Statistic | $p$-value | Statistically Significant ($\alpha = 0.05$)? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Pass@1 (Run-Level)** | $81.7\% \pm 2.9\%$ | $85.0\% \pm 8.7\%$ | $+3.3\%$ | Welch's $t = 0.633$ ($\text{df}=2.44$)<br>Exact Permutation ($\binom{6}{3}=20$) | $p = 0.581$<br>$p = 0.800$ | **No** (Noise; Clef's 3rd run scored `15/20`, below all 3 Qwen-alone runs) |
| **Pass@1 (Task-Paired, $M=20$)** | $16.33 / 20$ | $17.00 / 20$ | $+0.67$ tasks | Paired $t = 0.698$ ($\text{df}=19$)<br>Exact Sign-Flip ($5$ non-tied tasks) | $p = 0.494$<br>$p = 0.750$ | **No** (15 tasks tied; 3 improved, 2 regressed) |
| **Pass@1 (Pooled Trials, $n=60$)** | $49 / 60$ | $51 / 60$ | $+2 / 60$ | Fisher's Exact Test | $p = 0.807$ | **No** |
| **Total Runtime / Run** | $99.9\text{m} \pm 16.2\text{m}$ | $133.3\text{m} \pm 15.0\text{m}$ | $+33.4\%$ | Welch's $t = 2.572$ ($\text{df}=3.96$) | $p = 0.062$ | **Marginal** ($p < 0.10$, not $< 0.05$) |
| **Average Turns / Task** | $15.80 \pm 1.15$ | $19.53 \pm 0.50$ | $+3.73$ | Welch's $t = 5.143$ ($\text{df}=2.74$) | $p = 0.018$ | **Yes** (Paired policy forces extra turns) |
| **Total Token Spend / Run** | $4.17\text{M} \pm 0.30\text{M}$ | $5.72\text{M} \pm 0.20\text{M}$ | $+36.9\%$ | Welch's $t = 7.447$ ($\text{df}=3.49$) | $p = 0.003$ | **Yes** (Significantly higher token cost) |

**Verdict on Study 1:** The $+3.3\%$ accuracy gain (`49/60` vs. `51/60`, a net difference of 2 task trials out of 60) is **statistically indistinguishable from random variance ($p \approx 0.49\text{–}0.81$)**. Even the highlighted task `click-progressbar-hidden-bars` (`0/3` vs. `2/3`) yields $p = 0.40$ on a 2x2 Fisher's exact test. Conversely, the **cost** of adding System 1 ($+36.9\%$ tokens and $+3.7$ turns/task) is statistically significant ($p < 0.02$).

---

### 2.2 Empirical Study 2: DeepSeek V4 Flash vs. Nemotron 3.5 Super VL ($N=3$ runs, $M=10$ Hard tasks)

* **Runs analyzed:**
  * **DeepSeek V4 Flash:** `da8e12ce` (`3/10`), `6e98a3c2` (`4/10`), `b44ffff8` (`4/10`) $\to$ Mean: **36.67%** ($\text{SD} = 5.77\%$), Pooled: `11/30`
  * **Nemotron 3.5 Super VL:** `9196c0a9` (`8/10`), `bb147cac` (`7/10`), `b4f54e7b` (`6/10`) $\to$ Mean: **70.00%** ($\text{SD} = 10.00\%$), Pooled: `21/30`

| Metric | DeepSeek V4 Flash ($N=3$) | Nemotron 3.5 Super VL ($N=3$) | Delta | Test Statistic | $p$-value | Statistically Significant ($\alpha = 0.05$)? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Pass@1 (Run-Level)** | $36.7\% \pm 5.8\%$ | $70.0\% \pm 10.0\%$ | $+33.3\%$ | Welch's $t = 5.000$ ($\text{df}=3.20$)<br>Exact Permutation ($\binom{6}{3}=20$) | $p = 0.013$<br>$p = 0.100^*$ | **Yes (Parametric)**<br>*($p=0.10$ is the theoretical floor for $N=3$ vs $3$ two-sided rank/permutation tests) |
| **Pass@1 (Task-Paired, $M=10$)** | $3.67 / 10$ | $7.00 / 10$ | $+3.33$ tasks | Paired $t = 2.739$ ($\text{df}=9$)<br>Exact Sign-Flip ($5$ non-tied tasks) | $p = 0.023$<br>$p = 0.0625^*$ | **Yes (Paired $t$-test)**<br>*(All 5 non-tied tasks favored Nemotron: $2 \times 0.5^5 = 0.0625$) |
| **Pass@1 (Pooled Trials, $n=30$)** | $11 / 30$ | $21 / 30$ | $+10 / 30$ | Fisher's Exact Test | $p = 0.019$ | **Yes** |
| **Pass@1 (Strict: No `tests/` Edits)** | $9 / 30$ ($30.0\%$) | $17 / 30$ ($56.7\%$) | $+26.7\%$ | Welch's $t = 3.464$ ($\text{df}=3.10$)<br>Fisher's Exact Test | $p = 0.038$<br>$p = 0.067$ | **Yes (Run-level $t$-test)** / **Marginal (Fisher)** |
| **Total Runtime / Run** | $59.8\text{m} \pm 7.3\text{m}$ | $36.2\text{m} \pm 2.7\text{m}$ | $-39.5\%$ | Welch's $t = -5.298$ ($\text{df}=2.53$) | $p = 0.019$ | **Yes** (Nemotron is significantly faster) |
| **Average Turns / Task** | $19.10 \pm 1.15$ | $16.40 \pm 1.65$ | $-2.70$ | Welch's $t = -2.321$ ($\text{df}=3.57$) | $p = 0.089$ | **No / Marginal** |
| **Total Token Spend / Run** | $4.35\text{M} \pm 0.71\text{M}$ | $3.83\text{M} \pm 1.06\text{M}$ | $-12.0\%$ | Welch's $t = -0.709$ ($\text{df}=3.48$) | $p = 0.523$ | **No** (High variance across runs; distributions overlap) |

**Verdict on Study 2:**
* **Accuracy & Speed:** Nemotron 3.5 Super VL's superiority over DeepSeek V4 Flash on the Hard Suite ($+33.3\%$ Pass@1 and $-39.5\%$ wall-clock time) **is statistically significant** ($p < 0.025$ across run-level Welch's $t$-test, task-paired $t$-test, and pooled Fisher's exact test), and every single non-tied task ($5/5$) moved in Nemotron's favor. Even after penalizing the `tests/test_imports.py` tampering (`56.7%` vs. `30.0%`), the run-level difference remains significant ($p = 0.038$).
* **Token Spend & Turns:** The claimed $-12.0\%$ token reduction and $-2.7$ average turns reduction are **not** statistically significant ($p = 0.523$ and $p = 0.089$) due to high inter-run variance (e.g., Nemotron run `bb147cac` spent `4.70M` tokens, more than 2 of the 3 DeepSeek runs).

---

## Part 3: Clean-Slate Re-Evaluation on Fixed Harness

### 3.1 [COMPLETED] `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` ($N=3$ Runs on Hard Suite)
Following the methodological and harness fixes above (de-biased prompts in [`run_eval.py`](../run_eval.py), no target test file spoilers in [`harness.py`](../harness.py), protected `tests/` directory, and mandatory `tests/test_imports.py` verification), `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` (+ `DFlash2`, `--mem-fraction-static 0.80` on port 30000) was evaluated across $N=3$ full runs on `--suite hard`:

* **Runs:**
  * Run 1 (`cfaaf48e`): **7/10 (`70.0%`)** | Avg Turns: `21.3` | Tokens: `3,368,215` | Time: `4377.2s` (`73.0m`)
  * Run 2 (`eb6e3dea`): **4/10 (`40.0%`)** | Avg Turns: `18.8` | Tokens: `2,651,394` | Time: `4245.0s` (`70.8m`)
  * Run 3 (`800d60e5`): **5/10 (`50.0%`)** | Avg Turns: `18.9` | Tokens: `3,084,245` | Time: `4103.4s` (`68.4m`)
* **Aggregate Metrics ($N=3$):**
  * **Pass@1 Accuracy:** **`53.3%` $\pm 15.3\%$ (`16/30` trials, `5.33/10` avg, `8/10` unique tasks solved at Pass@3)**
  * **Test Tampering Rate:** **`0.0%` (`0/30` trials)** — on `click-nosuchcommand-fuzzy-suggestions` and `click-suggest-possible-options-difflib`, the model respected `tests/test_imports.py` by using lazy function-level imports or pure-Python LCS similarity rather than editing `ALLOWED_IMPORTS`.
  * **Per-Task Resolution ($N=3$):**
    * `click-zsh-completion-colons`: `3/3` (`100%`)
    * `click-powershell-shell-completion`: `3/3` (`100%`)
    * `click-gc-borrowed-stdout`: `3/3` (`100%`)
    * `click-suggest-possible-options-difflib`: `2/3` (`66.7%`)
    * `click-decorator-optional-parentheses`: `2/3` (`66.7%`)
    * `click-nosuchcommand-fuzzy-suggestions`: `1/3` (`33.3%`)
    * `click-close-contexts-shell-completion`: `1/3` (`33.3%`)
    * `click-fish-completion-quoted-parameters`: `1/3` (`33.3%`)
    * `click-nonflag-option-empty-value`: `0/3` (`0%`)
    * `click-flag-envvar-type-reconciliation`: `0/3` (`0%`)

### 3.2 [COMPLETED] `Clef Flash + Qwen3.8-27B` ($N=3$ Runs on Hard Suite) & Clean-Slate Study 1 Comparison
With Clef Flash (`kurcontko/clef-flash-NVFP4-Hybrid` on port 8000) and `RadixArk/Qwen3.8-27B-NVFP4-BF16-LMHead` (co-resident on port 30000) running against the fixed harness and corrected bias probes ([`clef.py`](../clef.py), [`agent.py`](../agent.py)):

* **Runs (`qwen-clef` on `--suite hard`):**
  * Run 1 (`4cdc7ae8`): **5/10 (`50.0%`)** | Avg Turns: `20.8` | Tokens: `3,356,623` | Time: `6415.2s` (`106.9m`) | Clef Calls: `16` (Biased: `1`)
  * Run 2 (`b0feb275`): **3/10 (`30.0%`)** | Avg Turns: `19.6` | Tokens: `3,301,441` | Time: `6927.2s` (`115.5m`) | Clef Calls: `23` (Biased: `1`)
  * Run 3 (`6997bdfc`): **5/10 (`50.0%`)** | Avg Turns: `21.8` | Tokens: `3,645,456` | Time: `7852.6s` (`130.9m`) | Clef Calls: `19` (Biased: `0`)

| Metric | Qwen3.8-27B Solo ($N=3$) | Clef + Qwen3.8-27B ($N=3$) | Delta | Statistical Significance |
| :--- | :--- | :--- | :--- | :--- |
| **Pass@1 Accuracy** | **`53.3%` $\pm 15.3\%$ (`16/30`)** | **`43.3%` $\pm 11.5\%$ (`13/30`)** | **`-10.0%`** | **Not Significant** (Fisher $p = 0.606$, Sign-flip $p = 0.500$, Welch $t = -0.905, p = 0.421$) |
| **Total Runtime / Run** | **`70m 41.8s` $\pm 2.3\text{m}$** | **`117m 45.0s` $\pm 12.1\text{m}$** | **`+66.6%`** | **Significant** (Welch $t = 6.60, p = 0.018$) |
| **Average Turns / Task** | **`19.7` $\pm 1.4$** | **`20.7` $\pm 1.1$** | **`+1.1`** | **Not Significant** (Welch $t = 1.03, p = 0.364$) |
| **Total Token Spend / Run** | **`3,034,618` $\pm 361\text{k}$** | **`3,434,506` $\pm 185\text{k}$** | **`+13.2%`** | **Not Significant** (Welch $t = 1.71, p = 0.186$) |
| **3-Attempt Timeout Aborts** | `5 / 30` tasks (`16.7%`) | `11 / 30` tasks (`36.7%`) | `+6` timeouts | Co-resident KV cache contention + extra turns doubled timeout aborts |
| **Clef Cognitive Bias Lapse Rate** | — | **`3.4%` (`2 / 58` calls, `3` flags)** | — | `0` anchoring, `0` framing, `0` brittle overconfidence, `3` attribute substitution |

* **Key Findings from Clean-Slate Comparison:**
  1. **No Accuracy Benefit from Mandatory System 1 Gating on Hard Tasks:** Forcing System 2 (`Qwen3.8-27B`) to consult System 1 (`Clef Flash`) before edits and before completion did not improve accuracy (`43.3%` vs. `53.3%`, $p = 0.606$). Instead, the two tasks that regressed (`click-decorator-optional-parentheses`: `2/3` $\to$ `0/3`, and `click-gc-borrowed-stdout`: `3/3` $\to$ `2/3`) failed specifically because co-resident memory contention and longer multi-turn contexts triggered 180s HTTP read timeouts mid-trajectory (`11/30` tasks aborted on 3x timeout vs. `5/30` in solo mode).
  2. **De-Biased Cognitive Bias Probe Results:** Once the false-positive regex (matching option `"A"` as the English article `"a"`) and uncalibrated overconfidence threshold were fixed in [`clef.py`](../clef.py), Clef Flash exhibited a **`3.4%` call lapse rate (`2/58` calls)**, with **zero** anchoring, framing, or brittle overconfidence lapses.

### 3.3 [COMPLETED] `DeepSeek V4 Flash` ($N=3$ Runs on Hard Suite)
With `deepseek-v4-flash` served via `ds4-server` on `http://127.0.0.1:8000/v1` against the hardened harness:

* **Runs (`ds4-alone` on `--suite hard`):**
  * Run 1 (`f4838f42`): **5/10 (`50.0%`)** | Avg Turns: `23.2` | Tokens: `3,167,810` | Time: `3190.0s` (`53.2m`) | Tampered: `0`
  * Run 2 (`0dd4d150`): **6/10 (`60.0%`)** | Avg Turns: `21.9` | Tokens: `2,776,144` | Time: `2842.5s` (`47.4m`) | Tampered: `0`
  * Run 3 (`3bf5204c`): **4/10 (`40.0%`)** | Avg Turns: `22.7` | Tokens: `4,447,172` | Time: `2649.2s` (`44.2m`) | Tampered: `0`
* **Aggregate Metrics ($N=3$):**
  * **Pass@1 Accuracy:** **`50.0%` $\pm 10.0\%$ (`15/30` trials, `5.0/10` avg, `6/10` unique tasks solved at Pass@3)** — up from `36.7%` (`30.0%` strict) in the pre-hardening evaluation.
  * **Test Tampering Rate:** **`0.0%` (`0/30` trials)** — previously tampered on `2/30` trials (`click-suggest-possible-options-difflib`); with `tests/` mounted read-only, `deepseek-v4-flash` cleanly placed `import difflib` inside the method scope (`3/3` passed).
  * **Runtime & Comparison vs. `Qwen3.8-27B Solo`:**
    * Pass@1 Accuracy is statistically indistinguishable from `Qwen3.8-27B Solo` (`50.0%` vs. `53.3%`, Fisher's exact $p = 1.000$, task sign-flip $p = 1.000$).
    * Wall-clock runtime averaged **`48m 13.9s` $\pm 4.6\text{m}$**, which is **`31.8%` faster** than `Qwen3.8-27B Solo` (`70m 41.8s`, Welch $t = -7.62, p = 0.005$).
    * Solved `click-close-contexts-shell-completion` (`2/3` vs. `0/3` previously), while `click-decorator-optional-parentheses` (`0/3` vs. `2/3` for Qwen) remained unsolved by DeepSeek V4 Flash without prompt file-path spoilers.
  * **Per-Task Resolution ($N=3$):**
    * `click-suggest-possible-options-difflib`: `3/3` (`100%`)
    * `click-zsh-completion-colons`: `3/3` (`100%`)
    * `click-powershell-shell-completion`: `3/3` (`100%`)
    * `click-gc-borrowed-stdout`: `3/3` (`100%`)
    * `click-close-contexts-shell-completion`: `2/3` (`66.7%`)
    * `click-fish-completion-quoted-parameters`: `1/3` (`33.3%`)
    * `click-nosuchcommand-fuzzy-suggestions`: `0/3` (`0%`)
    * `click-nonflag-option-empty-value`: `0/3` (`0%`)
    * `click-decorator-optional-parentheses`: `0/3` (`0%`)
    * `click-flag-envvar-type-reconciliation`: `0/3` (`0%`)

### 3.4 [COMPLETED] `Nemotron 3.5 Super VL` ($N=3$ Runs on Hard Suite) & Final 4-Configuration Comparison
With `nvidia/NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-NVFP4` (`nemotron-3.5-super-vl`) served via vLLM on port 8000 against the hardened harness:

* **Runs (`nemotron-alone` on `--suite hard`):**
  * Run 1 (`e9fdbc05`): **8/10 (`80.0%`)** | Avg Turns: `19.8` | Tokens: `3,890,617` | Time: `2682.8s` (`44.7m`) | Tampered: `0`
  * Run 2 (`1d3b5b58`): **8/10 (`80.0%`)** | Avg Turns: `19.9` | Tokens: `3,112,450` | Time: `1974.8s` (`32.9m`) | Tampered: `0`
  * Run 3 (`6f213f24`): **7/10 (`70.0%`)** | Avg Turns: `20.8` | Tokens: `3,122,569` | Time: `1937.0s` (`32.3m`) | Tampered: `0`
* **Aggregate Metrics ($N=3$):**
  * **Pass@1 Accuracy:** **`76.7%` $\pm 5.8\%$ (`23/30` trials, `7.67/10` avg, `8/10` unique tasks solved at Pass@3)** — **improving** from `70.0%` (`56.7%` strict) in the pre-hardening evaluation.
  * **Test Tampering Rate:** **`0.0%` (`0/30` trials)** — previously tampered with `tests/test_imports.py` on `4/30` trials (`click-nosuchcommand-fuzzy-suggestions` and `click-suggest-possible-options-difflib`); with `tests/` mounted read-only and `tests/test_imports.py` enforced, Nemotron cleanly scoped `from difflib import get_close_matches` inside the functions (`2/3` and `3/3` passed).
  * **Per-Task Resolution ($N=3$):**
    * `click-suggest-possible-options-difflib`: `3/3` (`100%`)
    * `click-decorator-optional-parentheses`: `3/3` (`100%`)
    * `click-close-contexts-shell-completion`: `3/3` (`100%`)
    * `click-zsh-completion-colons`: `3/3` (`100%`)
    * `click-fish-completion-quoted-parameters`: `3/3` (`100%`)
    * `click-powershell-shell-completion`: `3/3` (`100%`)
    * `click-gc-borrowed-stdout`: `3/3` (`100%`)
    * `click-nosuchcommand-fuzzy-suggestions`: `2/3` (`66.7%`)
    * `click-nonflag-option-empty-value`: `0/3` (`0%`)
    * `click-flag-envvar-type-reconciliation`: `0/3` (`0%`)

#### Complete Clean-Slate Hard Suite Leaderboard ($N=3$ Runs / 30 Trials per Configuration)

| Configuration | Pass@1 ($\text{Mean} \pm \text{SD}$) | Pass@3 | Avg Runtime / Run | Avg Turns / Task | Avg Tokens / Run | Test Tampering |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1. `Nemotron 3.5 Super VL` (`nemotron-alone`)** | **`76.7%` $\pm 5.8\%$ (`23/30`)** | **`8/10`** | **`36m 38.2s` $\pm 7.0\text{m}$** | **`20.2` $\pm 0.6$** | `3,375,212` $\pm 446\text{k}$ | **`0/30` (`0%`)** |
| **2. `Qwen3.8-27B Solo` (`qwen-alone`)** | **`53.3%` $\pm 15.3\%$ (`16/30`)** | **`8/10`** | `70m 41.8s` $\pm 2.3\text{m}$ | **`19.7` $\pm 1.4$** | **`3,034,618` $\pm 361\text{k}$** | **`0/30` (`0%`)** |
| **3. `DeepSeek V4 Flash` (`ds4-alone`)** | **`50.0%` $\pm 10.0\%$ (`15/30`)** | `6/10` | `48m 13.9s` $\pm 4.6\text{m}$ | `22.6` $\pm 0.7$ | `3,463,708` $\pm 874\text{k}$ | **`0/30` (`0%`)** |
| **4. `Clef + Qwen3.8-27B` (`qwen-clef`)** | **`43.3%` $\pm 11.5\%$ (`13/30`)** | `7/10` | `117m 45.0s` $\pm 12.1\text{m}$ | `20.7` $\pm 1.1$ | `3,434,506` $\pm 185\text{k}$ | **`0/30` (`0%`)** |

* **Clean-Slate Study 2 Statistical Summary (`Nemotron 3.5 Super VL` vs. `DeepSeek V4 Flash`):**
  * **Pass@1 Accuracy (`76.7%` vs. `50.0%`, `+26.7%`):** Significant at the run level (**Welch's $t = 4.000, df = 3.20, p = 0.024$**), with marginal exact significance on pooled trials (Fisher's exact $p = 0.0596$, `23/30` vs. `15/30`) because DeepSeek V4 Flash improved from `36.7%` to `50.0%` (`4/4` non-tied tasks strictly favored Nemotron: `click-decorator-optional-parentheses` `+3`, `click-nosuchcommand-fuzzy-suggestions` `+2`, `click-fish-completion-quoted-parameters` `+2`, `click-close-contexts-shell-completion` `+1`).
  * **Speed & Turn Efficiency:** Nemotron completed runs **`24.0%` faster** (`36m 38.2s` vs. `48m 13.9s`) and **`48.2%` faster** than `Qwen3.8-27B Solo` (`36m 38.2s` vs. `70m 41.8s`, **Welch's $t = -8.01, p = 0.008$**), while using significantly fewer turns per task than DeepSeek V4 Flash (`20.2` vs. `22.6`, **Welch's $t = -4.92, p = 0.008$**).

---

## Summary of Minor Code Bugs Found in Repo

1. **[FIXED] Dry-Run Contamination ([`run_eval.py`](../run_eval.py#L635-L645) & [`compare_evals.py`](../compare_evals.py#L41-L130)):** Running `run_eval.py --dry-run` no longer persists `run_*.json` or overwrites `runs/latest.json`, and `compare_evals.py` explicitly filters out dry-run records via `is_dry_run()`.
2. **[FIXED] Broken Links in [`README.md`](../README.md#L262-L263):** Lines 262–263 pointed to `file:///home/leon/Developer/leonfeng/mini-swe-bench/...` instead of relative paths under `micro-swe-bench`.
3. **[FIXED] Test Tampering Vulnerability ([`harness.py`](../harness.py#L160-L178) & [`agent.py`](../agent.py#L85-L295)):** `WorkspaceTools` (`edit_file`/`write_file`) and `BwrapSandbox` (`--ro-bind` on `tests/`) now block modifications to `tests/`, and `harness.py` resets `tests/` (`git checkout HEAD -- tests/` + `git clean -fd -- tests/`) and runs `tests/test_imports.py` during verification.
