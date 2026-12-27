"""Lesson 3: put the tool call in a loop and you have an agent.

This works, and it is missing nearly everything you would want before trusting it:
no permissions, no error handling, no context control, no check on the result.
Compare it with harness/agent.py. (Its one tool is read-only, so it is safe to run.)
"""

import json
from pathlib import Path

from harness.model import make_client, model_name

ROOT = Path(__file__).resolve().parent.parent / "examples" / "buggy_cart"
FILES = {path.name: path for path in ROOT.iterdir() if path.is_file()}
READ_FILE = {
    "type": "function",
    "name": "read_file",
    "description": "Read one file.",
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {"name": {"type": "string", "enum": sorted(FILES)}},
        "required": ["name"],
        "additionalProperties": False,
    },
}

client = make_client()
history = [{"role": "user", "content": "Read the code and its tests. Which tests will fail, and why?"}]

for turn in range(10):
    response = client.responses.create(
        model=model_name(),
        input=history,
        tools=[READ_FILE],
        store=False,
        include=["reasoning.encrypted_content"],
    )
    history += [item.model_dump(mode="json", exclude_none=True) for item in response.output]
    calls = [item for item in response.output if item.type == "function_call"]
    if not calls:
        print(response.output_text)
        break
    for call in calls:
        name = json.loads(call.arguments)["name"]
        print(f"turn {turn + 1}: reading {name}")
        history.append(
            {"type": "function_call_output", "call_id": call.call_id, "output": FILES[name].read_text()}
        )
