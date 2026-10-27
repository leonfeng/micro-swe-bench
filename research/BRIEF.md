Evaluating open-weight models for agentic coding requires moving beyond single-function synthesis benchmarks (like HumanEval or MBPP). In an agent loop, models fail not because they don't know syntax, but because they hallucinate tool schemas, mangle search-and-replace diffs, lose context across multi-turn tool outputs, or enter infinite thrashing loops when a test fails.

High-signal evaluation projects you can build locally isolate and stress-test those specific agentic failure modes.

## **The "Micro SWE-bench" Local Harness**

Rather than downloading the heavy 100GB+ Docker environments of full SWE-bench, build a lightweight local runner (e.g., using Python and git worktree) around 15–20 historical commits from libraries you know well.

> * **How it works:**  
    1. Pick closed PRs that include both a bug fix and a newly added regression test.  
    2. Check out the repository right before that commit, apply *only* the new test (which will fail), and hand the agent the issue description and access to tools (read\_file, list\_directory, run\_bash, apply\_diff).  
    3. The agent must locate the cause, modify the codebase, and verify the test passes.  
> * **Failure modes it exposes:** Repo navigation discipline (does it waste context dumping entire directory trees with ls \-laR?) and root-cause localization (does it edit the test to make it pass, or fix the actual application logic?).  
> * **Metrics:** Pass@1, total turns to resolution, context token bloat (ratio of tokens spent reading files vs. writing code).

## **Suggested Scoring Framework**

Evaluate models across three distinct layers rather than a single pass/fail number:

| Evaluation Layer | What It Measures | Target Behavior |
| :---- | :---- | :---- |
| **Syntactic & Format Discipline** | Diff syntax, valid JSON tool calls, exact path references | 0 invalid tool calls or broken patches |
| **Context & Token Efficiency** | Targeted exploration vs. dumping entire files into context | Low input token spend per resolved issue |
| **Trajectory Recovery** | How the model acts when a tool call returns an error or test failure | Pivots hypothesis within ≤2 turns without repeating commands |

## **The Agent Evaluation Harness**

Here is a minimal, self-contained evaluation harness using Python's subprocess, git worktree, and pytest.

It creates an isolated worktree for each evaluation task, applies the reproduction test patch, verifies that the bug reproduces (fails first), executes the agent against the isolated directory, checks whether the test passes, and cleans up the worktree.

(See `./harness.py` for the code.)

### **Key Mechanics**

> * **No Repo Contamination:** git worktree add \--detach creates a separate working tree sharing the exact same .git object store without switching branches or altering uncommitted changes in your main checkout.  
> * **Fail-First Validation (baseline\_failed):** Before running the agent, the harness asserts that the reproduction test actually fails. If an eval task passes before the agent touches anything, it gets flagged as invalid.  
> * **Hermetic Cleanup:** The git\_worktree context manager executes git worktree remove \--force followed by git worktree prune inside a finally block, ensuring dead worktrees are scrubbed even if the agent crashes, times out, or raises an uncaught exception.  
> * **Pluggable Agent Interface:** The agent\_fn signature takes only (worktree\_path: Path, issue\_text: str), keeping the benchmark runner agnostic to whether the agent uses Aider, OpenCode, a custom tool-calling loop, or raw diff streaming.

## **The Agent Loop**

Here is a minimal, multi-turn agent loop that adheres to standard OpenAI-compatible function calling (supported by local inference servers like vLLM, SGLang, and Ollama).

It enforces workspace isolation (sandboxing path traversals to the worktree), exposes read\_file, write\_file, and run\_bash, and plugs directly into the agent\_fn(worktree: Path, issue\_text: str) interface from the previous harness.

(See `./agent.py` for the code.)

### **Key Design Details for Open-Weight Models**

> 1. **Path Traversal Sandboxing:** \_resolve() uses Python's Path.is\_relative\_to() to prevent the model from navigating out of the temporary worktree via ../ or targeting absolute paths like /etc or \~/.bashrc.  
> 2. **Context Window Protection:** read\_file caps line output with a truncation notice. Without this, open-weight models frequently crash their own context windows by dumping massive minified bundles, lockfiles, or datasets into the conversation.  
> 3. **Execution Grounding:** run\_bash captures both stdout and stderr alongside the explicit exit code. Models rely heavily on seeing \[Exit code: 0\] vs. \[Exit code: 1\] to break out of hallucinated loops where they assume a test failed when it actually succeeded (or vice versa).  
> 4. **Clean Exit Trigger:** When the model reaches a solution and runs pytest successfully, it omits further tool\_calls and outputs a natural language summary. The loop detects not message.tool\_calls and terminates immediately.

## **Ideal Library: pallets/click**

For a lightweight, local evaluation harness, **pallets/click** (the command-line interface library behind Flask) is the gold standard.

#### **Why It Fits the Criteria**

> 1. **Zero Native Compilation:** Pure Python with minimal runtime dependencies (colorama on Windows). You never have to wait for C/Rust extensions to build when creating a new worktree.  
> 2. **Sub-Second Test Runs:** The entire test suite runs in under 2 seconds with pytest. An agent can execute 10 test iterations in under 20 seconds.  
> 3. **Multi-File Architectural Depth:** Logic is divided across discrete abstractions (core.py, parser.py, formatting.py, types.py, exceptions.py). A bug in option parsing often requires inspecting both parser.py and core.py, preventing single-file shortcutting.  
> 4. **Clean PR Hygiene:** Pallets requires PRs to bundle regression tests in tests/test\_\*.py alongside the bug fix, making it straightforward to extract (base\_commit, test\_patch, src\_patch).

*(Runner-up options: **marshmallow-code/marshmallow** for schema serialization or **andialbrecht/sqlparse** for AST/tokenization edge cases.)*

### **How to Incorporate It into the Project**

The pipeline consists of three steps:

> 1. **Pre-install a unified virtual environment** so test commands don't reinstall dependencies per worktree.  
> 2. **Extract benchmark tasks from closed Git PRs** (separating the test patch from the source fix).  
> 3. **Execute the task loader** inside the harness.

`project/`  
`├── harness.py           # Worktree lifecycle & runner`  
`├── agent.py             # LLM tool loop (read_file, write_file, run_bash)`  
`├── task_loader.py       # Extracts tasks from Git history`  
`└── repos/`  
    `└── click/           # Local clone of pallets/click`

#### **Step 1: Clone the Repo & Prepare the Environment**

Clone click once and create an environment that references the source tree via PYTHONPATH rather than an editable install (which breaks across ephemeral worktrees):

`# Clone the target repository locally`  
`git clone https://github.com/pallets/click.git repos/click`

`# Create a virtual environment with pytest and click test dependencies`  
`uv venv .venv`  
`source .venv/bin/activate`  
`uv pip install pytest pytest-cov`

#### **Step 2: Build a Task Extractor (task\_loader.py)**

A bug-fix commit generally touches both src/click/ (the fix) and tests/ (the regression test). This utility takes a commit SHA, verifies the structure, and outputs a ready-to-run EvalTask.

(See `./task_loader.py` for the code.)

#### **Step 3: Define Benchmark Instances**

Find commits in click history where a PR resolved an issue. Example real commit: 3bb10ba (fixing custom param type validation):

(See `./run_eval.py` for the code.)

### **Key Operational Detail: PYTHONPATH Isolation**

When executing tests inside an ad-hoc git worktree, pytest must resolve click from \<worktree\>/src/click, not from the host environment.

In your run\_cmd function inside harness.py, inject the current worktree directory into the execution environment:

`def run_cmd(cmd: list[str], cwd: Path, timeout: int = 60) -> subprocess.CompletedProcess[str]:`  
    `env = os.environ.copy()`  
    `# Force python to load the local worktree source directory`  
    `env["PYTHONPATH"] = f"{cwd / 'src'}:{env.get('PYTHONPATH', '')}"`

    `return subprocess.run(`  
        `cmd,`  
        `cwd=cwd,`  
        `capture_output=True,`  
        `text=True,`  
        `timeout=timeout,`  
        `env=env,`  
    `)`

This guarantees zero-cost, hermetic imports for every task without having to run `pip install \-e .` during each worktree creation.