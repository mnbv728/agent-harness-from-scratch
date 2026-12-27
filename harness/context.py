"""Context: choose what the model sees on each turn.

The model remembers nothing between calls. Its whole world is the instructions,
the history and the tool schemas that the harness sends each time.
"""

from pathlib import Path

INSTRUCTIONS = """\
You are a careful coding agent working in a small workspace through tools.
Look at the relevant files before changing them. Make the smallest change that works.
Run the tests after a change. If a tool returns an error, read it and adapt.
When the task is finished, reply with a short summary and no tool calls."""

CLEARED = "[old tool output cleared to save space; call the tool again if you need it]"


def build_instructions(root: Path) -> str:
    """Add the project's own AGENTS.md to the base instructions, if it has one."""
    notes = root / "AGENTS.md"
    if notes.is_file():
        return f"{INSTRUCTIONS}\n\nProject notes from AGENTS.md:\n{notes.read_text()}"
    return INSTRUCTIONS


def clear_old_outputs(history: list[dict], keep: int = 4) -> tuple[list[dict], int]:
    """Blank all but the newest `keep` tool outputs. Returns (history, number cleared).

    The items stay in place, because the API needs every function_call to have a
    matching function_call_output. Only the bulky text goes.
    """
    outputs = [i for i, item in enumerate(history) if item.get("type") == "function_call_output"]
    old = outputs[:-keep] if keep else outputs
    old = [i for i in old if history[i]["output"] != CLEARED]
    trimmed = list(history)
    for i in old:
        trimmed[i] = {**history[i], "output": CLEARED}
    return trimmed, len(old)
