# Agent harness from scratch

A language model can only read text and write text. It can't open a file, run a
test, or remember what you said a minute ago. An **agent harness** is the ordinary
program around the model that makes those things happen:

> **agent = model + harness**

Claude Code, Codex and Cursor's agent all have a harness inside. This repo is a small
one, written in plain Python with no agent framework, so you can read all of it. It
uses the OpenAI API, and its demo task is to fix a buggy project until the tests pass.

## Contents

- [Quick start](#quick-start)
- [The idea in one picture](#the-idea-in-one-picture)
- [Learn it in four steps](#learn-it-in-four-steps)
- [Reading a real run](#reading-a-real-run)
- [What each part does, and why it exists](#what-each-part-does-and-why-it-exists)
- [Experiments to try](#experiments-to-try)
- [Command reference](#command-reference)
- [Safety and cost](#safety-and-cost)
- [What is missing](#what-is-missing)

## Quick start

You need [uv](https://docs.astral.sh/uv/), which also fetches a suitable Python (3.10+).

**Without an API key.** The model's replies are prewritten, but the harness around them
is real: it really edits files, blocks calls and runs tests.

```bash
uv sync
uv run python -m harness --offline --yes
```

**With an API key.** Create one at <https://platform.openai.com/api-keys>, then:

```bash
cp .env.example .env        # then set OPENAI_token=sk-... in .env
uv run python -m harness    # asks before each edit or command
```

The variable is called `OPENAI_token`, with that exact capitalisation.
`OPENAI_API_KEY` also works. To change the model, set `OPENAI_MODEL`.

## The idea in one picture

```mermaid
flowchart TD
    T[Your task] --> C[Build the context:<br/>instructions + history + tool schemas]
    C --> M[Call the model]
    M --> Q{Did it ask<br/>for a tool?}
    Q -- yes --> P{Is that<br/>allowed?}
    P -- yes --> X[Run the tool]
    P -- no --> D[Write a denial]
    X --> R[Add the result to the history]
    D --> R
    R --> C
    Q -- "no, it says it's done" --> V{Does the<br/>check pass?}
    V -- no --> F[Add the failure to the history]
    F --> C
    V -- yes --> S[Stop]
```

Only one box is the model. The rest is the harness. It can also stop early, for
example when it reaches the turn limit or the token budget.

Two facts explain most of the design:

1. **The model is stateless.** It remembers nothing between calls, so the harness
   resends the history on every turn. "Memory" is whatever the harness includes.
2. **The model never does anything.** A "tool call" is a piece of JSON saying what the
   model *would like* to happen. The harness decides whether it does.

## Learn it in four steps

The lessons are short scripts that build up to the full harness. They need an API key.

| Step | Run | What you learn |
|---|---|---|
| 1 | `uv run python -m lessons.01_model_only` | Asked about a file on your disk, a bare model has no way to look. |
| 2 | `uv run python -m lessons.02_one_tool_call` | The model asks for the file, *your code* reads it, and a second request carries the answer back. |
| 3 | `uv run python -m lessons.03_minimal_loop` | Repeat step 2 until the model stops asking, and you have an agent. |
| 4 | `uv run python -m harness` | Everything the loop in step 3 lacks before you would trust it. |

Then read [`harness/agent.py`](harness/agent.py). `Agent.run` is the whole idea, and its
numbered comments follow the picture above.

## Reading a real run

This is an excerpt from `uv run python -m harness --offline --yes`. The first word on
each line says which part is acting.

**The harness blocks a shortcut.** The model tries to make a failing test pass by
changing the test:

```text
      says | Maybe the test is wrong.
      tool | edit_file {"path": "test_cart.py", "old": "180", "new": "190"}
permission | deny (test_cart.py is protected)
    result | DENIED (test_cart.py is protected). Do not retry the same call; adapt or explain.
```

The denial goes back to the model as the tool's result, so it can change its approach.

**The harness doesn't take the model's word for it.** The model fixes one bug of two and
announces success. The harness runs the tests itself and sends the failure back:

```text
      says | All done! The discount bug is fixed.
    verify | not done yet: the check failed
     model | turn 6: 1442 tokens in, 93 out, 1 tool call(s)
      says | One test still fails: an empty cart divides by zero.
```

Watch `tokens in` as well. It climbs from 571 on turn 1 to over 1,600 on turn 8, because
the growing history is resent each time.

Those replies were written to show off these two moments. A live model picks its own path
and may do neither.

Every run is saved under `runs/`, with the edited files and a `trace.jsonl` holding the
full event log.

## What each part does, and why it exists

| Part | File | The problem it solves |
|---|---|---|
| Loop | [`agent.py`](harness/agent.py) | One model call can't finish a task with several steps. |
| Model adapter | [`model.py`](harness/model.py) | Keeps provider details in one place. |
| Tools | [`tools.py`](harness/tools.py) | The model can't touch the world by itself. |
| Permissions | [`permissions.py`](harness/permissions.py) | The model may ask for something you don't want. |
| Context | [`context.py`](harness/context.py) | The history grows until it is slow, costly, or too long. |
| Verification | `make_verifier` in [`__main__.py`](harness/__main__.py) | The model may say it is done when it isn't. |
| Limits | `Limits` in [`agent.py`](harness/agent.py) | A confused agent could loop forever. |
| Trace | [`trace.py`](harness/trace.py) | You can't debug what you can't see. |

### Tools

Each tool is a *schema* the model sees and a *function* that runs. The descriptions matter,
because they are all the model knows about the tool.

Errors are written for the model too. If an edit doesn't match, the reply says to re-read
the file. A failed tool call never crashes the loop; it becomes text the model can react to.

### Permissions

Every tool has a risk level, and the policy maps each level to a decision:

| Mode | Read | Write | Run a command |
|---|---|---|---|
| default | allow | ask you | ask you |
| `--yes` | allow | allow | allow |
| `--read-only` | allow | deny | deny |

This shows a useful distinction. "Please don't edit the tests" in a prompt is a *request*,
which the model may ignore. The rule in `permissions.py` is *enforced* on the file tools
however persuasive the model is.

### Context

The model sees the base instructions, the workspace's `AGENTS.md` if there is one, the
history, and the tool schemas. When a call exceeds `--context-limit` input tokens, the
harness blanks all but the four newest tool outputs. The model can call a tool again if it
needs something back.

This has a price. Changing old history can defeat the provider's prompt cache and can make
the API discard earlier reasoning, so the harness only does it past the limit.

### Why the history includes "reasoning" items

The harness sends `store=False`, so OpenAI doesn't keep the conversation for it. Reasoning
models return their reasoning as encrypted items, and the harness sends those back unchanged
with the tool results. You can't read them, but dropping them would lose the model's train
of thought.

## Experiments to try

Change one thing and predict the result before you run it.

1. **Refuse an edit.** Run `uv run python -m harness` and answer `n`. How does the model adapt?
2. **Starve it of turns.** Add `--max-turns 3`. Which stop reason do you get?
3. **Shrink its memory.** Run `uv run python -m harness --offline --yes --context-limit 900`
   and look for the `context` lines.
4. **Remove the safety net.** Set `verify=None` in `__main__.py` and rerun the offline demo.
   It stops at "All done!" with a bug still in the code.
5. **Add a tool.** Add a `search_text` tool to `build_tools`. The loop needs no changes.
6. **Weaken a description.** Change `edit_file`'s to "Edits." and compare the traces.

## Command reference

```bash
uv run python -m harness                              # fix the bundled project
uv run python -m harness "Add a function that counts items"
uv run python -m harness --workspace ~/code/thing --read-only "Explain this project"
uv run python -m harness --workspace ~/code/thing --verify "python -m unittest" "Fix the tests"
uv run python -m unittest                             # test the harness itself; no API calls
```

| Option | Meaning |
|---|---|
| `--offline` | Replay the scripted demo. No key needed. |
| `--workspace DIR` | Work directly on a folder. Without it, the agent gets a fresh copy of the example. |
| `--verify CMD` | A command that must succeed before the agent may finish. |
| `--yes` / `--read-only` | Approve, or deny, every write and command. |
| `--max-turns N` | Maximum number of model calls (default 20). |
| `--token-budget N` | Stop once the run has used this many tokens (default 200,000). |
| `--context-limit N` | Input tokens in one call before old outputs are cleared (default 20,000). |

## Safety and cost

- **This is not a sandbox.** The file tools can't leave the workspace, but `run_command`
  runs a real program as you. It could reach other files, use the network, or change a
  protected test. Read each command before approving it, and use `--yes` only on work you
  can afford to lose. The `--verify` command also runs without asking.
- **File contents are sent to OpenAI.** Anything the agent reads goes to the API, so don't
  point it at a folder containing secrets.
- **Text in files can influence the model.** A malicious file might contain instructions
  aimed at the agent. This is called prompt injection, and it is why permissions belong in
  code and not in the prompt.
- **Your key** stays in `.env`, which git ignores. It is removed from the environment of
  commands the agent runs, though an approved command could still read the file.
- **Runs cost money.** The token budget is checked between calls, so a run can go over by
  one call.

## What is missing

Production harnesses add more. Each of these makes a good next exercise:

- **Real isolation**: run commands in a container or virtual machine.
- **Summarising**: replace old history with a summary, rather than blanking tool outputs.
- **Sub-agents**: a tool that starts a second `Agent` with its own clean history.
- **Saved sessions**: write the history to disk and resume later.
- **Streaming**: show the reply as it is written.
- **MCP**: load tools from external servers through a standard protocol.
- **Evaluations**: run many tasks repeatedly and measure how often the harness succeeds.
