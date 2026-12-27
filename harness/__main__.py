"""Command line entry point: wires the parts together. `python -m harness --help`"""

import argparse
import shutil
from datetime import datetime
from pathlib import Path

import openai

from .agent import Agent, Limits
from .context import build_instructions
from .demo import DEMO_STEPS, DEMO_TASK
from .model import OpenAIModel, ScriptedModel
from .permissions import ASK_BEFORE_CHANGES, AUTO_APPROVE, READ_ONLY, Policy, ask_in_terminal
from .tools import build_tools, run_process
from .trace import Trace

REPO = Path(__file__).resolve().parent.parent


def make_verifier(command: str, root: Path):
    def verify() -> str | None:
        try:
            code, output = run_process(command, root)
        except Exception as error:
            return f"Could not run `{command}`: {error}"
        return None if code == 0 else f"`{command}` exited with {code}\n{output}"

    return verify


def main() -> int:
    parser = argparse.ArgumentParser(prog="harness", description="A small agent harness for learning.")
    parser.add_argument("task", nargs="?", help="what to do (default: fix the bundled buggy project)")
    parser.add_argument("--workspace", type=Path, help="work on this folder directly (default: a fresh demo copy)")
    parser.add_argument("--verify", metavar="CMD", help="command that must exit 0 before the agent may finish")
    parser.add_argument("--offline", action="store_true", help="replay a scripted model; needs no API key")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--yes", action="store_true", help="approve every write and command without asking")
    mode.add_argument("--read-only", action="store_true", help="deny every write and command")
    parser.add_argument("--max-turns", type=int, default=Limits.max_turns)
    parser.add_argument("--token-budget", type=int, default=Limits.token_budget)
    parser.add_argument("--context-limit", type=int, default=Limits.context_limit)
    args = parser.parse_args()

    if args.offline and (args.task or args.workspace or args.read_only):
        parser.error("--offline replays the bundled demo, so it takes no task, --workspace or --read-only")
    if args.workspace and not args.task:
        parser.error("give a task when you use --workspace")
    if args.workspace and not args.workspace.is_dir():
        parser.error(f"{args.workspace} is not a folder")

    model = ScriptedModel(DEMO_STEPS) if args.offline else OpenAIModel()

    run_dir = REPO / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir.mkdir(parents=True)
    if args.workspace:
        root = args.workspace.resolve()
    else:
        root = run_dir / "workspace"
        shutil.copytree(REPO / "examples" / "buggy_cart", root, ignore=shutil.ignore_patterns("__pycache__"))

    check = args.verify or ("python -m unittest" if not args.task else None)
    rules = AUTO_APPROVE if args.yes else READ_ONLY if args.read_only else ASK_BEFORE_CHANGES
    agent = Agent(
        model=model,
        tools=build_tools(root),
        policy=Policy(root, dict(rules), protected=("test_*.py",)),
        approve=ask_in_terminal,
        instructions=build_instructions(root),
        verify=make_verifier(check, root) if check and not args.read_only else None,
        limits=Limits(args.max_turns, args.token_budget, args.context_limit),
        trace=Trace(run_dir / "trace.jsonl"),
    )
    print(f"model: {model.name}\nworkspace: {root}\n")
    try:
        result = agent.run(args.task or DEMO_TASK)
    except openai.OpenAIError as error:
        print(f"\nOpenAI request failed: {error}")
        return 1
    except KeyboardInterrupt:
        print("\nStopped by you.")
        return 130
    print(f"\n{result.text}\n\ntrace: {run_dir / 'trace.jsonl'}")
    return 0 if result.stop_reason == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
