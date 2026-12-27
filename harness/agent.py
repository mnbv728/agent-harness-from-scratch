"""The agent loop. Start reading here: everything else is a helper for `run`."""

import json
from dataclasses import dataclass, field
from typing import Callable

from .context import clear_old_outputs
from .model import Reply, ToolCall
from .permissions import Policy
from .tools import Tool, truncate
from .trace import Trace


@dataclass
class Limits:
    max_turns: int = 20  # model calls
    token_budget: int = 200_000  # input + output tokens, summed over the run
    context_limit: int = 20_000  # input tokens in one call before old outputs are cleared


@dataclass
class Result:
    stop_reason: str  # completed, max_turns, token_budget, refused, or an API status
    text: str
    turns: int
    tokens: int


@dataclass
class Agent:
    model: object  # anything with .respond(instructions, history, tools) -> Reply
    tools: dict[str, Tool]
    policy: Policy
    approve: Callable[[Tool, dict], bool]
    instructions: str
    verify: Callable[[], str | None] | None = None  # returns a problem, or None if all is well
    limits: Limits = field(default_factory=Limits)
    trace: Trace = field(default_factory=Trace)

    def run(self, task: str) -> Result:
        history: list[dict] = [{"role": "user", "content": task}]
        schemas = [tool.schema() for tool in self.tools.values()]
        tokens = 0
        text = ""
        self.trace("task", task)

        for turn in range(1, self.limits.max_turns + 1):
            # 1. Ask the model what to do next. It sees the whole history every time.
            reply: Reply = self.model.respond(self.instructions, history, schemas)
            history.extend(reply.items)
            tokens += reply.input_tokens + reply.output_tokens
            text = reply.text or text
            self.trace(
                "model",
                f"turn {turn}: {reply.input_tokens} tokens in, {reply.output_tokens} out, "
                f"{len(reply.tool_calls)} tool call(s)",
                items=reply.items,
            )
            if reply.text:
                self.trace("says", reply.text)

            # 2. Stop if the reply is unusable or the money has run out.
            if reply.status != "completed":
                return self._stop(reply.status, text, turn, tokens)
            if reply.refused:
                return self._stop("refused", text, turn, tokens)

            # 3. No tool calls means the model thinks it is done. Check that claim.
            if not reply.tool_calls:
                problem = self.verify() if self.verify else None
                if problem is None:
                    return self._stop("completed", text, turn, tokens)
                self.trace("verify", "not done yet: the check failed", problem=problem)
                history.append(
                    {"role": "user", "content": f"The automatic check failed. Keep going.\n{truncate(problem)}"}
                )

            if tokens >= self.limits.token_budget:
                return self._stop("token_budget", text, turn, tokens)

            # 4. Otherwise run each requested tool and record what it returned.
            for call in reply.tool_calls:
                output = truncate(self._execute(call))
                self.trace("result", output, call_id=call.call_id)
                history.append(
                    {"type": "function_call_output", "call_id": call.call_id, "output": output}
                )

            # 5. Shrink the history before it outgrows the context window.
            if reply.input_tokens > self.limits.context_limit:
                history, cleared = clear_old_outputs(history)
                if cleared:
                    self.trace("context", f"cleared {cleared} old tool output(s)")

        return self._stop("max_turns", text, self.limits.max_turns, tokens)

    def _execute(self, call: ToolCall) -> str:
        """Validate, authorise and run one call. Failures become text the model can read."""
        self.trace("tool", f"{call.name} {call.arguments}", call_id=call.call_id)
        tool = self.tools.get(call.name)
        if tool is None:
            return f"ERROR: unknown tool {call.name}. Available: {', '.join(self.tools)}"
        try:
            arguments = json.loads(call.arguments)
            if not isinstance(arguments, dict) or set(arguments) != set(tool.parameters):
                return f"ERROR: {tool.name} needs exactly these arguments: {list(tool.parameters)}"
            decision, reason = self.policy.decide(tool, arguments)
            if decision == "ask":
                decision = "allow" if self.approve(tool, arguments) else "deny"
                reason = "the user's answer"
            self.trace("permission", f"{decision} ({reason})", call_id=call.call_id)
            if decision != "allow":
                return f"DENIED ({reason}). Do not retry the same call; adapt or explain."
            return tool.run(**arguments)
        except Exception as error:  # a broken tool call must not crash the loop
            return f"ERROR: {type(error).__name__}: {error}"

    def _stop(self, reason: str, text: str, turns: int, tokens: int) -> Result:
        self.trace("stop", f"{reason} after {turns} turn(s), {tokens} tokens")
        return Result(reason, text, turns, tokens)
