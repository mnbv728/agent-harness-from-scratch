"""Tools: the functions the model may ask the harness to run.

A tool has two halves. The schema is what the model sees. The function is what
actually runs, on your machine, with your permissions.
"""

import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MAX_OUTPUT_CHARS = 8_000
COMMAND_TIMEOUT_SECONDS = 30


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, str]  # argument name -> description (all are strings)
    risk: str  # "read", "write" or "execute"; the permission policy uses this
    run: Callable[..., str]

    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    name: {"type": "string", "description": text}
                    for name, text in self.parameters.items()
                },
                "required": list(self.parameters),
                "additionalProperties": False,
            },
        }


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    """Keep the start and the end; errors are usually at one or the other."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[... {len(text) - 2 * half} characters cut ...]\n{text[-half:]}"


def resolve_inside(root: Path, path: str) -> Path:
    """Turn a model-supplied path into a real one, refusing to leave the workspace."""
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()):
        raise PermissionError(f"{path} is outside the workspace")
    return target


def run_process(command: str, cwd: Path) -> tuple[int, str]:
    """Run one program with no shell, a time limit, and your API key removed."""
    argv = shlex.split(command)
    if not argv:
        raise ValueError("empty command")
    if argv[0] in ("python", "python3"):
        argv[0] = sys.executable
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("OPENAI_TOKEN", "OPENAI_API_KEY")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=COMMAND_TIMEOUT_SECONDS,
    )
    return done.returncode, done.stdout


def build_tools(root: Path) -> dict[str, Tool]:
    """Create the tool set for one workspace."""

    def list_files() -> str:
        files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
        return "\n".join(files) or "(empty)"

    def read_file(path: str) -> str:
        return resolve_inside(root, path).read_text()

    def write_file(path: str, content: str) -> str:
        target = resolve_inside(root, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        return f"wrote {len(content)} characters to {path}"

    def edit_file(path: str, old: str, new: str) -> str:
        target = resolve_inside(root, path)
        text = target.read_text()
        count = text.count(old) if old else 0
        if count != 1:
            # Say what to do next: tool errors are prompts for the model.
            raise ValueError(f"`old` must match exactly once but matched {count} times; re-read the file")
        target.write_text(text.replace(old, new))
        return f"edited {path}"

    def run_command(command: str) -> str:
        code, output = run_process(command, root)
        return f"exit code {code}\n{output}"

    path = "File path relative to the workspace"
    tools = [
        Tool("list_files", "List every file in the workspace.", {}, "read", list_files),
        Tool("read_file", "Read a text file.", {"path": path}, "read", read_file),
        Tool(
            "write_file",
            "Create or overwrite a text file. Prefer edit_file for existing files.",
            {"path": path, "content": "The complete new content"},
            "write",
            write_file,
        ),
        Tool(
            "edit_file",
            "Replace one exact piece of text in a file.",
            {"path": path, "old": "Exact text to replace; must occur once", "new": "Replacement text"},
            "write",
            edit_file,
        ),
        Tool(
            "run_command",
            "Run one program in the workspace. No shell: pipes, && and redirects do not work.",
            {"command": "For example: python -m unittest"},
            "execute",
            run_command,
        ),
    ]
    return {tool.name: tool for tool in tools}
