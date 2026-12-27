"""Permissions: decide whether a requested tool call may run.

A rule in the prompt is a request. A rule here is enforced, whatever the model says.
"""

from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

from .tools import Tool, resolve_inside

ASK_BEFORE_CHANGES = {"read": "allow", "write": "ask", "execute": "ask"}
AUTO_APPROVE = {"read": "allow", "write": "allow", "execute": "allow"}
READ_ONLY = {"read": "allow", "write": "deny", "execute": "deny"}


@dataclass
class Policy:
    root: Path
    rules: dict[str, str] = field(default_factory=lambda: dict(ASK_BEFORE_CHANGES))
    protected: tuple[str, ...] = ()  # file name patterns the file tools may not change

    def decide(self, tool: Tool, arguments: dict) -> tuple[str, str]:
        """Return ("allow" | "ask" | "deny", reason)."""
        if tool.risk == "write":
            name = resolve_inside(self.root, arguments["path"]).name.lower()
            if any(fnmatch(name, pattern) for pattern in self.protected):
                return "deny", f"{name} is protected"
        return self.rules[tool.risk], f"policy for {tool.risk} tools"


def ask_in_terminal(tool: Tool, arguments: dict) -> bool:
    print(f"\n  The agent wants to use {tool.name}:")
    for name, value in arguments.items():
        # repr keeps control characters from disguising what you are approving.
        print(f"    {name} = {value!r}")
    try:
        return input("  Allow? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False
