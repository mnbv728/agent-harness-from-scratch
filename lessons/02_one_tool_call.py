"""Lesson 2: a "tool call" is just structured text. Your code does the work.

Two requests: the model asks for a file, we read it, the model answers.
"""

import json
from pathlib import Path

from harness.model import make_client, model_name

ROOT = Path(__file__).resolve().parent.parent / "examples" / "buggy_cart"
READ_CART = {
    "type": "function",
    "name": "read_cart",
    "description": "Return the source code of cart.py.",
    "strict": True,
    "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
}

client = make_client()
settings = dict(
    model=model_name(), tools=[READ_CART], store=False, include=["reasoning.encrypted_content"]
)
history = [{"role": "user", "content": "How many functions are defined in cart.py?"}]

first = client.responses.create(input=history, **settings)
history += [item.model_dump(mode="json", exclude_none=True) for item in first.output]

for item in first.output:
    if item.type == "function_call":
        print("The model asked for:", json.dumps({"name": item.name, "arguments": item.arguments}))
        print("Nothing has run yet. Now our code reads the file.\n")
        source = (ROOT / "cart.py").read_text()
        history.append({"type": "function_call_output", "call_id": item.call_id, "output": source})

second = client.responses.create(input=history, **settings)
print("The model answered:", second.output_text)
