#!/usr/bin/env python3
"""
Minimal multi-turn agent loop for local models with tool execution.
Compatible with OpenAI-style tool-calling endpoints (vLLM, SGLang, Ollama).
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from typing import Any
from openai import OpenAI


# =====================================================================
# 1. Tool Implementations (Sandboxed to Worktree)
# =====================================================================

class WorkspaceTools:
    """Provides file and shell operations bounded strictly to the worktree root."""

    def __init__(self, root: Path, bash_timeout: int = 30):
        self.root = root.resolve()
        self.bash_timeout = bash_timeout

    def _resolve(self, path_str: str) -> Path:
        resolved = (self.root / path_str).resolve()
        if not resolved.is_relative_to(self.root):
            raise PermissionError(f"Access denied: '{path_str}' is outside workspace root.")
        return resolved

    def read_file(self, path: str, max_lines: int = 500) -> str:
        """Reads up to max_lines of a file within the workspace."""
        try:
            target = self._resolve(path)
            if not target.is_file():
                return f"Error: File '{path}' does not exist."
            lines = target.read_text(errors="replace").splitlines()
            if len(lines) > max_lines:
                preview = "\n".join(lines[:max_lines])
                return f"{preview}\n\n[Warning: Output truncated at {max_lines} lines. {len(lines)} total lines.]"
            return "\n".join(lines)
        except Exception as e:
            return f"Error reading file: {e}"

    def write_file(self, path: str, content: str) -> str:
        """Overwrites or creates a file with content."""
        try:
            target = self._resolve(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
            return f"Successfully wrote {len(content.encode('utf-8'))} bytes to '{path}'."
        except Exception as e:
            return f"Error writing file: {e}"

    def run_bash(self, command: str) -> str:
        """Runs a bash command inside the workspace directory."""
        try:
            res = subprocess.run(
                ["bash", "-c", command],
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=self.bash_timeout,
            )
            output = []
            if res.stdout:
                output.append(f"[stdout]\n{res.stdout.strip()}")
            if res.stderr:
                output.append(f"[stderr]\n{res.stderr.strip()}")
            if not output:
                output.append("[Command executed with no output]")
            output.append(f"[Exit code: {res.returncode}]")
            return "\n".join(output)
        except subprocess.TimeoutExpired:
            return f"Error: Command timed out after {self.bash_timeout}s."
        except Exception as e:
            return f"Error running bash command: {e}"

    def dispatch(self, tool_name: str, args: dict[str, Any]) -> str:
        if tool_name == "read_file":
            return self.read_file(args["path"])
        elif tool_name == "write_file":
            return self.write_file(args["path"], args["content"])
        elif tool_name == "run_bash":
            return self.run_bash(args["command"])
        return f"Error: Unknown tool '{tool_name}'."


# =====================================================================
# 2. Tool Definitions (JSON Schema for the Model)
# =====================================================================

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a file at the specified relative path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write or overwrite a file at the specified relative path with new content.",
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
            "description": "Execute a shell command within the repository root (e.g. pytest, git status, grep).",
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

SYSTEM_PROMPT = """You are an expert autonomous software engineer.
You are tasked with resolving a bug or issue in a codebase.
You have access to tools to inspect files, write code, and run shell commands (including running tests).
Work methodically:
1. Locate the failing tests and inspect the relevant implementation files.
2. Formulate a targeted fix.
3. Apply the changes using write_file.
4. Run the test command via run_bash to verify the fix passes without introducing regressions.
5. Once verified, respond with a final summary of your changes.
"""


# =====================================================================
# 3. Multi-Turn Agent Loop
# =====================================================================

def make_agent(
    model_name: str,
    base_url: str = "http://localhost:8000/v1",
    api_key: str = "EMPTY",
    max_turns: int = 15,
):
    """
    Returns an agent_fn(worktree: Path, issue_text: str) compatible
    with the evaluation harness.
    """
    client = OpenAI(base_url=base_url, api_key=api_key)

    def agent_fn(worktree: Path, issue_text: str) -> None:
        tools = WorkspaceTools(root=worktree)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Issue to resolve:\n\n{issue_text}"},
        ]

        for turn in range(1, max_turns + 1):
            response = client.chat.completions.create(
                model=model_name,
                messages=messages,
                tools=AGENT_TOOLS,
                tool_choice="auto",
                temperature=0.0,
            )

            choice = response.choices[0]
            message = choice.message
            messages.append(message.model_dump())

            # If no tools are called, the agent has finished its work or responded with text
            if not message.tool_calls:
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
                    output = f"Tool execution error: {e}"

                # Append tool result back into context
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": output,
                })

    return agent_fn


# =====================================================================
# 4. Wiring into the Evaluation Harness
# =====================================================================
if __name__ == "__main__":
    # Create the agent pointing to a local model endpoint (vLLM / SGLang)
    agent = make_agent(
        model_name="Qwen/Qwen2.5-Coder-32B-Instruct",
        base_url="http://localhost:8000/v1",
        max_turns=12,
    )

    # Plug directly into the previous harness:
    # result = run_eval_task(sample_task, agent)
    # print(f"Resolved: {result.resolved}")