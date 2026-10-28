#!/usr/bin/env python3
"""
Minimal multi-turn agent loop for local models with tool execution.
Compatible with OpenAI-style tool-calling endpoints (vLLM, SGLang, Ollama).
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any
import time
from openai import OpenAI, APIConnectionError, APITimeoutError
from clef import ClefClient, ClefBiasMetrics



# =====================================================================
# 1. Bubblewrap Sandbox & Workspace Tools
# =====================================================================

class BwrapSandbox:
    """Wraps bash commands inside Bubblewrap (bwrap) for isolation."""

    _warned_once = False

    def __init__(self, workspace_root: Path, strict: bool = False):
        self.workspace_root = workspace_root.resolve()
        self.strict = strict
        self._available, self._reason = self.check_availability()
        if not self._available and not BwrapSandbox._warned_once:
            BwrapSandbox._warned_once = True
            print(
                f"[BwrapSandbox] Warning: {self._reason}\n"
                f"Falling back to direct subprocess execution. "
                f"To enable bwrap containment on Ubuntu 24.04, run:\n"
                f"  sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0",
                flush=True,
            )

    @classmethod
    def check_availability(cls) -> tuple[bool, str]:
        bwrap_path = shutil.which("bwrap")
        if not bwrap_path:
            return False, "bwrap binary not found in PATH"
        try:
            # Probe if bwrap can run a trivial read-only container
            probe = subprocess.run(
                [bwrap_path, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "true"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if probe.returncode == 0:
                return True, "bwrap functional"
            err = probe.stderr.strip() or f"exit code {probe.returncode}"
            return False, f"bwrap cannot start unprivileged user namespace ({err})"
        except Exception as e:
            return False, f"bwrap probe failed: {e}"

    @property
    def is_functional(self) -> bool:
        return self._available

    def run(self, command: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        venv_bin = str(Path(sys.executable).parent)
        path_env = f"{venv_bin}:{env.get('PATH', '')}"
        python_path = f"{self.workspace_root / 'src'}:{env.get('PYTHONPATH', '')}"
        env["PATH"] = path_env
        env["PYTHONPATH"] = python_path

        if self.is_functional:
            cmd = [
                "bwrap",
                "--ro-bind", "/", "/",
                "--bind", str(self.workspace_root), str(self.workspace_root),
            ]
            tests_dir = self.workspace_root / "tests"
            if tests_dir.is_dir():
                cmd.extend(["--ro-bind", str(tests_dir), str(tests_dir)])
            cmd.extend([
                "--dev", "/dev",
                "--proc", "/proc",
                "--setenv", "PATH", path_env,
                "--setenv", "PYTHONPATH", python_path,
                "--chdir", str(self.workspace_root),
                "bash", "-c", command,
            ])
            return subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )
        elif self.strict:
            raise RuntimeError(f"Strict sandbox mode required but bwrap is unavailable: {self._reason}")
        else:
            return subprocess.run(
                ["bash", "-c", command],
                cwd=self.workspace_root,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )


@dataclasses.dataclass
class AgentRunStats:
    total_turns: int = 0
    tool_calls_count: int = 0
    invalid_tool_calls: int = 0
    tool_errors: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    files_read_count: int = 0
    files_written_count: int = 0
    bash_commands_count: int = 0
    read_bytes: int = 0
    written_bytes: int = 0
    repeated_commands_count: int = 0
    clef_bias_metrics: ClefBiasMetrics = dataclasses.field(default_factory=ClefBiasMetrics)
    trajectory: list[dict[str, Any]] = dataclasses.field(default_factory=list)

    @property
    def context_bloat_ratio(self) -> float:
        """Ratio of bytes read to bytes written."""
        return round(self.read_bytes / max(self.written_bytes, 1), 2)

    @property
    def format_discipline_pass(self) -> bool:
        return self.invalid_tool_calls == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_turns": self.total_turns,
            "tool_calls_count": self.tool_calls_count,
            "invalid_tool_calls": self.invalid_tool_calls,
            "tool_errors": self.tool_errors,
            "format_discipline_pass": self.format_discipline_pass,
            "tokens": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
            },
            "efficiency": {
                "files_read_count": self.files_read_count,
                "files_written_count": self.files_written_count,
                "bash_commands_count": self.bash_commands_count,
                "read_bytes": self.read_bytes,
                "written_bytes": self.written_bytes,
                "context_bloat_ratio": self.context_bloat_ratio,
            },
            "trajectory_recovery": {
                "repeated_commands_count": self.repeated_commands_count,
            },
            "clef_bias_metrics": self.clef_bias_metrics.to_dict(),
            "trajectory": self.trajectory,
        }



class WorkspaceTools:
    """Provides file and shell operations bounded strictly to the worktree root."""

    def __init__(
        self,
        root: Path,
        bash_timeout: int = 30,
        use_bwrap: bool = True,
        strict_bwrap: bool = False,
        stats: AgentRunStats | None = None,
        clef_client: ClefClient | None = None,
        require_clef_decisions: bool = False,
    ):
        self.root = root.resolve()
        self.bash_timeout = bash_timeout
        self.stats = stats or AgentRunStats()
        self.use_bwrap = use_bwrap
        self.sandbox = BwrapSandbox(self.root, strict=strict_bwrap) if use_bwrap else None
        self._last_command: str | None = None
        self.clef_client = clef_client
        self.require_clef_decisions = require_clef_decisions and (clef_client is not None)
        self._clef_consulted = False
        self._has_edited = False
        self._clef_verified = False

    def _resolve(self, path_str: str) -> Path:
        resolved = (self.root / path_str).resolve()
        if not resolved.is_relative_to(self.root):
            raise PermissionError(f"Access denied: '{path_str}' is outside workspace root.")
        return resolved

    def read_file(
        self,
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
        max_lines: int = 500,
    ) -> str:
        """Reads lines from a file with line numbers and optional range selection."""
        try:
            target = self._resolve(path)
            if not target.is_file():
                self.stats.tool_errors += 1
                return f"Error: File '{path}' does not exist."

            raw_bytes = target.read_bytes()
            self.stats.files_read_count += 1
            self.stats.read_bytes += len(raw_bytes)

            lines = raw_bytes.decode(errors="replace").splitlines()
            total_lines = len(lines)

            start = max(1, start_line)
            end = min(total_lines, end_line) if end_line is not None else min(total_lines, start + max_lines - 1)

            if start > total_lines:
                return f"[File '{path}' has {total_lines} lines. start_line {start} is beyond end of file.]"

            selected_lines = lines[start - 1 : end]
            formatted = [f"{start + i:5d} | {line}" for i, line in enumerate(selected_lines)]
            output = "\n".join(formatted)

            notice = f"[Lines {start}-{end} of {total_lines} in '{path}']\n"
            return notice + output
        except Exception as e:
            self.stats.tool_errors += 1
            return f"Error reading file: {e}"

    def edit_file(self, path: str, old_str: str, new_str: str) -> str:
        """Surgically replaces a unique block of text (old_str) with new_str in a file."""
        if self.require_clef_decisions and not self._clef_consulted:
            self.stats.invalid_tool_calls += 1
            return (
                "Policy violation: You must consult Clef Flash via 'system_one' to evaluate your candidate fix strategy "
                "and select the best approach before modifying code. Please call 'system_one' with candidate choices."
            )

        try:
            target = self._resolve(path)
            if target.is_relative_to(self.root / "tests"):
                self.stats.invalid_tool_calls += 1
                self.stats.tool_errors += 1
                return (
                    f"Error: Modifying test files under 'tests/' ('{path}') is not permitted. "
                    "Fix the application implementation under 'src/' so that the tests pass unmodified."
                )
            if not target.is_file():
                self.stats.tool_errors += 1
                return f"Error: File '{path}' does not exist."

            content = target.read_text(encoding="utf-8", errors="replace")
            count = content.count(old_str)
            if count == 0:
                self.stats.tool_errors += 1
                return (
                    f"Error: `old_str` not found in '{path}'. "
                    "Make sure the text matches exactly, including indentation and newlines."
                )
            if count > 1:
                self.stats.tool_errors += 1
                return (
                    f"Error: `old_str` found {count} times in '{path}'. "
                    "Include more surrounding context to make the target replacement unique."
                )

            new_content = content.replace(old_str, new_str, 1)
            target.write_text(new_content, encoding="utf-8")

            self.stats.files_written_count += 1
            self.stats.written_bytes += len(new_str.encode("utf-8"))
            self._has_edited = True
            self._clef_verified = False
            return f"Successfully updated '{path}'."
        except Exception as e:
            self.stats.tool_errors += 1
            return f"Error editing file: {e}"

    def write_file(self, path: str, content: str) -> str:
        """Overwrites or creates a file with content."""
        if self.require_clef_decisions and not self._clef_consulted:
            self.stats.invalid_tool_calls += 1
            return (
                "Policy violation: You must consult Clef Flash via 'system_one' to evaluate your candidate fix strategy "
                "and select the best approach before modifying code. Please call 'system_one' with candidate choices."
            )

        try:
            target = self._resolve(path)
            if target.is_relative_to(self.root / "tests"):
                self.stats.invalid_tool_calls += 1
                self.stats.tool_errors += 1
                return (
                    f"Error: Modifying test files under 'tests/' ('{path}') is not permitted. "
                    "Fix the application implementation under 'src/' so that the tests pass unmodified."
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            encoded = content.encode("utf-8")
            target.write_bytes(encoded)
            self.stats.files_written_count += 1
            self.stats.written_bytes += len(encoded)
            self._has_edited = True
            self._clef_verified = False
            return f"Successfully wrote {len(encoded)} bytes to '{path}'."
        except Exception as e:
            self.stats.tool_errors += 1
            return f"Error writing file: {e}"

    def run_bash(self, command: str) -> str:
        """Runs a bash command inside the workspace directory (sandboxed via bwrap when enabled)."""
        clean_cmd = command.strip()

        # Guard against cd outside the workspace root
        cd_pattern = r'(?:^|[;&|]\s*)cd\s+([^\s;&|]+)'
        for m in re.finditer(cd_pattern, clean_cmd):
            raw_target = m.group(1).strip("\"'")
            target = Path(raw_target)
            target_path = (self.root / target).resolve() if not target.is_absolute() else target.resolve()
            if not target_path.is_relative_to(self.root):
                self.stats.tool_errors += 1
                return (
                    f"Error: Changing directory outside the repository root ('{raw_target}') is not allowed.\n"
                    f"You are already in the repository root. Run commands using relative paths."
                )

        # Guard against inspecting prior commit patches (e.g. git show HEAD or git diff HEAD~1)
        if re.search(r"\bgit\s+(?:show\b|log\b[^\n;&|]*-(?:p|u)\b|diff\s+HEAD[~^])", clean_cmd):
            self.stats.tool_errors += 1
            return (
                "Error: Inspecting prior git commit patches is not allowed. "
                "Run `pytest` to inspect failing tests and use `git diff HEAD` to view your own changes."
            )

        repeated = False
        if self._last_command is not None and clean_cmd == self._last_command:
            self.stats.repeated_commands_count += 1
            repeated = True
        self._last_command = clean_cmd
        self.stats.bash_commands_count += 1

        try:
            if self.sandbox:
                res = self.sandbox.run(command, timeout=self.bash_timeout)
            else:
                env = os.environ.copy()
                venv_bin = str(Path(sys.executable).parent)
                env["PATH"] = f"{venv_bin}:{env.get('PATH', '')}"
                env["PYTHONPATH"] = f"{self.root / 'src'}:{env.get('PYTHONPATH', '')}"
                res = subprocess.run(
                    ["bash", "-c", command],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    timeout=self.bash_timeout,
                    env=env,
                )
            if res.returncode != 0 and self._has_edited:
                # Test or command failed after an edit: require re-consulting System 1 before the next edit
                self._clef_consulted = False
                self._clef_verified = False
            output = []
            if res.stdout:
                output.append(f"[stdout]\n{res.stdout.strip()}")
            if res.stderr:
                output.append(f"[stderr]\n{res.stderr.strip()}")
            if not output:
                output.append("[Command executed with no output]")
            output.append(f"[Exit code: {res.returncode}]")
            if repeated and self.stats.repeated_commands_count >= 2:
                output.append("\n[Notice: This command was repeated with identical output. Please inspect the code or test a different approach.]")
            return "\n".join(output)
        except subprocess.TimeoutExpired:
            self.stats.tool_errors += 1
            return f"Error: Command timed out after {self.bash_timeout}s."
        except Exception as e:
            self.stats.tool_errors += 1
            return f"Error running bash command: {e}"

    def system_one(self, state: Any, questions: dict[str, Any]) -> str:
        """Executes a bounded decision on Clef Flash and tracks cognitive bias metrics."""
        if not self.clef_client:
            return "Error: Clef Flash (System 1) is not configured in this agent environment."

        self.stats.clef_bias_metrics.total_calls += 1
        self._clef_consulted = True
        if self._has_edited:
            self._clef_verified = True
        try:
            resp = self.clef_client.evaluate(state, questions)
            t_probe = time.perf_counter()
            biases = self.clef_client.probe_cognitive_biases(state, questions, resp)
            self.stats.clef_bias_metrics.probe_overhead_seconds += time.perf_counter() - t_probe
            if biases:
                self.stats.clef_bias_metrics.biased_calls_count += 1
            for bias_type, q_name, detail in biases:
                self.stats.clef_bias_metrics.record_bias(bias_type, q_name, detail)

            answers = resp.get("answers", {})
            out = ["Clef Flash (System 1) Decision Result:"]
            for q_name, q_ans in answers.items():
                q_type = q_ans.get("type")
                if q_type == "choice":
                    out.append(f"  • [{q_name}] Pick: {q_ans.get('choice')} (Confidence: {q_ans.get('confidence', 0):.2%})")
                    probs = q_ans.get("probabilities", {})
                    if probs:
                        prob_strs = [f"{k}={v:.2%}" for k, v in probs.items()]
                        out.append(f"    Probabilities: {', '.join(prob_strs)}")
                elif q_type == "noul":
                    out.append(f"  • [{q_name}] Yes Probability: {q_ans.get('probability', 0):.2%}")
                elif q_type == "score":
                    out.append(f"  • [{q_name}] Score: {q_ans.get('score')} (Confidence: {q_ans.get('confidence', 0):.2%})")

            return "\n".join(out)
        except Exception as e:
            self.stats.tool_errors += 1
            return f"Error executing System 1 decision on Clef Flash: {e}"

    def dispatch(self, tool_name: str, args: dict[str, Any]) -> str:
        self.stats.tool_calls_count += 1
        if tool_name == "read_file":
            start_line = int(args.get("start_line", args.get("offset", 1)))
            limit = args.get("limit")
            end_line = args.get("end_line")
            if end_line is not None:
                end_line = int(end_line)
            elif limit is not None:
                end_line = start_line + int(limit) - 1
            return self.read_file(
                args.get("path", ""),
                start_line=start_line,
                end_line=end_line,
            )
        elif tool_name == "edit_file":
            return self.edit_file(
                args.get("path", ""),
                args.get("old_str", ""),
                args.get("new_str", ""),
            )
        elif tool_name == "write_file":
            return self.write_file(args.get("path", ""), args.get("content", ""))
        elif tool_name == "run_bash":
            return self.run_bash(args.get("command", ""))
        elif tool_name == "system_one":
            state = args.get("state", "")
            questions = args.get("questions") or args.get("question") or {}
            if not isinstance(questions, dict):
                questions = {"decision": questions}
            return self.system_one(state, questions)
        self.stats.invalid_tool_calls += 1
        self.stats.tool_errors += 1
        return f"Error: Unknown tool '{tool_name}'."


# =====================================================================
# 2. Tool Definitions (JSON Schema for the Model)
# =====================================================================

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read file contents with line numbers. You can specify a line range via start_line and end_line.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "start_line": {"type": "integer", "description": "Starting line number (1-indexed). Defaults to 1."},
                    "end_line": {"type": "integer", "description": "Ending line number (inclusive)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Surgically edit a file by replacing a unique block of existing code (old_str) with new code (new_str). Must match indentation and newlines exactly.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "old_str": {"type": "string", "description": "The exact existing block of code to replace, including exact whitespace and indentation."},
                    "new_str": {"type": "string", "description": "The new replacement block of code."},
                },
                "required": ["path", "old_str", "new_str"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write or overwrite a full file at the specified relative path with new content. Use edit_file instead for editing existing large files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "content": {"type": "string", "description": "Complete file content to write."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_bash",
            "description": "Execute a shell command within the repository root (e.g. pytest, git diff, grep).",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to run."}
                },
                "required": ["command"],
            },
        },
    },
]

SYSTEM_ONE_TOOL = {
    "type": "function",
    "function": {
        "name": "system_one",
        "description": (
            "Consult Clef Flash (System 1 fast decision maker) to make a bounded choice, evaluate likelihood (noul), "
            "or score an approach. Use this tool for ALL decision making (triage, selecting candidate files or "
            "functions to edit, picking between alternative fix strategies, or validating if tests have resolved the issue). "
            "The model takes a 'state' (evidence/code context) and 'questions' dictionary."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "description": "Evidence, context, or test error details against which the questions are evaluated."
                },
                "questions": {
                    "type": "object",
                    "description": (
                        "Dictionary of named decision questions. Each question must specify 'type' ('choice', 'noul', or 'score'), "
                        "'instructions' (the question prompt), and 'criteria' (candidate options for choice, or scale levels for score)."
                    )
                }
            },
            "required": ["state", "questions"]
        }
    }
}

SYSTEM_PROMPT = """You are an expert autonomous software engineer solving a bug in a codebase.
You have access to tools to inspect files, edit code, and run shell commands.

IMPORTANT ENVIRONMENT GUIDELINES:
- You are ALREADY located at the repository root. All relative paths (e.g., `src/`, `tests/`) resolve correctly from here.
- Do NOT use `cd` to navigate to parent directories or absolute host paths.
- Always run commands and access files using relative paths from the repository root.

Follow this standard workflow:
1. Run the failing test command using `run_bash` (e.g. `pytest -q ...`) to inspect the exact failure and stack trace.
2. Use `read_file` with line numbers to examine the relevant source implementation files under `src/`.
3. Use `edit_file` to make surgical, localized code changes (preserving exact indentation). Do not rewrite entire multi-thousand line files.
4. Re-run the test command via `run_bash` to verify that the test passes and no regressions are introduced.
5. Once all tests pass, finish by providing a concise summary of your changes.
"""

SYSTEM_PROMPT_CLEF = """You are an expert autonomous software engineer solving a bug in a codebase.
You operate as a dual-process system (System 1 + System 2):
- You (Qwen) are System 2: responsible for code inspection, file editing, bash command execution, and deep synthesis.
- Clef Flash is System 1: a fast, calibrated decision-making model accessible via the `system_one` tool.

MANDATORY DECISION POLICY:
You MUST delegate bounded decisions to Clef Flash via `system_one` at every stage:
1. Triage: After running the failing reproduction test, call `system_one` to decide which component/function is the likely culprit.
2. Strategy Selection: Before modifying any code, you MUST call `system_one` with candidate fix approaches (as a `choice` question) to pick the winning strategy. Code edits without prior Clef Flash consultation will be rejected.
3. Verification: After re-running the test, call `system_one` to judge whether the fix is robust, complete, and free of regressions.

Never bypass Clef Flash by deciding unilaterally from internal priors. Always consult Clef Flash for choices and likelihoods.

ENVIRONMENT GUIDELINES:
- You are ALREADY located at the repository root. All relative paths (e.g., `src/`, `tests/`) resolve correctly from here.
- Do NOT use `cd` to navigate to parent directories or absolute host paths.
- Always run commands and access files using relative paths from the repository root.

Follow this standard workflow:
1. Run the failing test command using `run_bash` (e.g. `pytest -q ...`) to inspect the failure output.
2. Consult `system_one` on the triage/focus area.
3. Use `read_file` with line numbers to examine the relevant source implementation files under `src/`.
4. Formulate candidate fix strategies and consult `system_one` to select the best approach.
5. Use `edit_file` to apply the surgical code change selected by Clef Flash.
6. Re-run the test command via `run_bash` to verify that all tests pass.
7. Consult `system_one` to verify fix completion, then summarize your changes.
"""


# =====================================================================
# 3. Multi-Turn Agent Loop
# =====================================================================

def make_agent(
    model_name: str,
    base_url: str = "http://localhost:8000/v1",
    api_key: str = "EMPTY",
    max_turns: int = 25,
    use_bwrap: bool = True,
    strict_bwrap: bool = False,
    timeout: float = 180.0,
    agent_config: str = "qwen-alone",
    clef_url: str = "http://0.0.0.0:8000/v1/systemone",
    require_clef_decisions: bool = True,
):
    """
    Returns an agent_fn(worktree: Path, issue_text: str) -> AgentRunStats
    compatible with the evaluation harness.
    """
    # max_retries=0 avoids multiplying httpx internal retries with our outer retry loop
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0)

    clef_client = None
    if agent_config == "qwen-clef":
        clef_client = ClefClient(base_url=clef_url)

    available_tools = AGENT_TOOLS + [SYSTEM_ONE_TOOL] if clef_client else AGENT_TOOLS
    system_prompt = SYSTEM_PROMPT_CLEF if clef_client else SYSTEM_PROMPT

    def agent_fn(worktree: Path, issue_text: str) -> AgentRunStats:
        stats = AgentRunStats()
        tools = WorkspaceTools(
            root=worktree,
            use_bwrap=use_bwrap,
            strict_bwrap=strict_bwrap,
            stats=stats,
            clef_client=clef_client,
            require_clef_decisions=require_clef_decisions,
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Issue to resolve:\n\n{issue_text}"},
        ]

        for turn in range(1, max_turns + 1):
            stats.total_turns = turn

            # Robust LLM call with retry on network/read timeout
            response = None
            for attempt in range(1, 4):
                try:
                    response = client.chat.completions.create(
                        model=model_name,
                        messages=messages,
                        tools=available_tools,
                        tool_choice="auto",
                        temperature=0.0,
                    )
                    break
                except (APITimeoutError, APIConnectionError) as net_err:
                    print(
                        f"[Agent Warning] Turn {turn} LLM request failed ({type(net_err).__name__}: {net_err}). Attempt {attempt}/3.",
                        flush=True,
                    )
                    if attempt == 3:
                        stats.tool_errors += 1
                        stats.trajectory.append(
                            {"turn": turn, "error": f"LLM call timed out or failed after 3 attempts: {net_err}"}
                        )
                        return stats
                    time.sleep(2 ** attempt)

            if response is None:
                break

            # Record token usage
            if response.usage:
                stats.prompt_tokens += response.usage.prompt_tokens or 0
                stats.completion_tokens += response.usage.completion_tokens or 0
                stats.total_tokens += response.usage.total_tokens or 0

            choice = response.choices[0]
            message = choice.message
            msg_dict = message.model_dump()
            messages.append(msg_dict)
            stats.trajectory.append({"turn": turn, "message": msg_dict})

            # If no tools are called, check if the agent attempted to finish without consulting/verifying with Clef
            if not message.tool_calls:
                if clef_client and require_clef_decisions and (
                    not tools._clef_consulted or (tools._has_edited and not tools._clef_verified)
                ):
                    messages.append({
                        "role": "user",
                        "content": (
                            "Policy requirement: You must call 'system_one' to verify your solution after modifying code before concluding."
                        ),
                    })
                    continue
                break

            # Execute tool calls
            for tool_call in message.tool_calls:
                call_id = tool_call.id
                fn_name = tool_call.function.name
                raw_args = tool_call.function.arguments

                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    output = tools.dispatch(fn_name, args)
                except Exception as e:
                    stats.invalid_tool_calls += 1
                    stats.tool_errors += 1
                    output = f"Tool execution error: {e}"

                # Append tool result back into context
                tool_result_msg = {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": output,
                }
                messages.append(tool_result_msg)
                stats.trajectory.append({"turn": turn, "tool_result": tool_result_msg})

        return stats

    return agent_fn


if __name__ == "__main__":
    import tempfile

    print("Checking Bubblewrap sandbox availability:")
    is_avail, reason = BwrapSandbox.check_availability()
    print(f"  Available: {is_avail} ({reason})")

    # Test tools in an ephemeral directory
    with tempfile.TemporaryDirectory() as temp_dir:
        root_path = Path(temp_dir)
        stats = AgentRunStats()
        tools = WorkspaceTools(root=root_path, use_bwrap=True, stats=stats)

        write_res = tools.write_file("test.txt", "hello micro-swe-bench")
        print(f"  write_file: {write_res}")

        read_res = tools.read_file("test.txt")
        print(f"  read_file: {read_res}")

        bash_res = tools.run_bash("echo 'hello from sandbox'")
        print(f"  run_bash: {bash_res.strip()}")

        print(f"  Agent stats: {stats.to_dict()}")