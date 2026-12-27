"""The model adapter: the only file that knows about OpenAI.

The rest of the harness sees a `Reply`. Swap this file and you swap providers.
"""

import json
import os
from dataclasses import dataclass

from dotenv import load_dotenv
from openai import OpenAI

DEFAULT_MODEL = "gpt-6-luna"


@dataclass
class ToolCall:
    call_id: str
    name: str
    arguments: str  # JSON text written by the model, so it is untrusted input


@dataclass
class Reply:
    items: list[dict]  # raw output items, replayed verbatim on the next turn
    text: str
    tool_calls: list[ToolCall]
    input_tokens: int
    output_tokens: int
    status: str = "completed"
    refused: bool = False


def make_client() -> OpenAI:
    load_dotenv()
    key = os.environ.get("OPENAI_token") or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit(
            "No API key found. Run `cp .env.example .env` and set OPENAI_token, "
            "or try the demo without a key: `uv run python -m harness --offline`"
        )
    return OpenAI(api_key=key)


def model_name() -> str:
    return os.environ.get("OPENAI_MODEL") or DEFAULT_MODEL


def parse_items(items: list[dict]) -> tuple[str, list[ToolCall], bool]:
    """Pull the text, tool calls and refusal flag out of raw output items."""
    text, calls, refused = [], [], False
    for item in items:
        if item["type"] == "function_call":
            calls.append(ToolCall(item["call_id"], item["name"], item["arguments"]))
        elif item["type"] == "message":
            for part in item["content"]:
                if part["type"] == "refusal":
                    refused = True
                    text.append(part["refusal"])
                elif part["type"] == "output_text":
                    text.append(part["text"])
    return "\n".join(text), calls, refused


class OpenAIModel:
    def __init__(self, client: OpenAI | None = None, name: str | None = None):
        self.client = client or make_client()
        self.name = name or model_name()

    def respond(self, instructions: str, history: list[dict], tools: list[dict]) -> Reply:
        response = self.client.responses.create(
            model=self.name,
            instructions=instructions,
            input=history,
            tools=tools,
            # The harness owns the conversation, so nothing is kept server-side.
            # Reasoning then has to travel in our history, in encrypted form.
            store=False,
            include=["reasoning.encrypted_content"],
        )
        items = [item.model_dump(mode="json", exclude_none=True) for item in response.output]
        text, calls, refused = parse_items(items)
        usage = response.usage
        return Reply(
            items=items,
            text=text,
            tool_calls=calls,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            status=response.status or "completed",
            refused=refused,
        )


class ScriptedModel:
    """Plays back prewritten replies. Used by --offline and by the tests.

    Each step is (text, [(tool_name, arguments), ...]). There is no intelligence
    here, which is the point: everything else you see happen is the harness.
    """

    name = "scripted (no API calls)"

    def __init__(self, steps: list[tuple[str, list[tuple[str, dict]]]]):
        self.steps = list(steps)
        self.turn = 0

    def respond(self, instructions: str, history: list[dict], tools: list[dict]) -> Reply:
        if self.turn == len(self.steps):  # for example, because you denied an edit
            return Reply([], "The script has no more replies.", [], 0, 0, status="script_ended")
        said, wanted = self.steps[self.turn]
        self.turn += 1
        items: list[dict] = []
        if said:
            items.append(
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": said}],
                }
            )
        for n, (name, arguments) in enumerate(wanted):
            items.append(
                {
                    "type": "function_call",
                    "call_id": f"call_{self.turn}_{n}",
                    "name": name,
                    "arguments": json.dumps(arguments),
                }
            )
        text, calls, refused = parse_items(items)
        # Roughly four characters per token: good enough for a simulation.
        sent = len(instructions) + len(json.dumps(history)) + len(json.dumps(tools))
        return Reply(items, text, calls, sent // 4, len(json.dumps(items)) // 4, refused=refused)
