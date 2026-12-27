"""Each test pins down one promise the harness makes. None of them call the API."""

import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from openai import OpenAI

from harness.__main__ import make_verifier
from harness.agent import Agent, Limits
from harness.context import CLEARED, clear_old_outputs
from harness.demo import DEMO_STEPS, DEMO_TASK
from harness.model import OpenAIModel, ScriptedModel
from harness.permissions import ASK_BEFORE_CHANGES, AUTO_APPROVE, READ_ONLY, Policy
from harness.tools import build_tools, run_process, truncate
from harness.trace import Trace

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "buggy_cart"


class Recorder(ScriptedModel):
    """A scripted model that remembers what it was sent."""

    def __init__(self, steps):
        super().__init__(steps)
        self.seen = []

    def respond(self, instructions, history, tools):
        self.seen.append(json.loads(json.dumps(history)))
        return super().respond(instructions, history, tools)


class HarnessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "workspace"
        shutil.copytree(EXAMPLE, self.root, ignore=shutil.ignore_patterns("__pycache__"))

    def agent(self, steps, rules=AUTO_APPROVE, approve=lambda tool, args: False, **kwargs):
        self.model = Recorder(steps)
        return Agent(
            model=self.model,
            tools=build_tools(self.root),
            policy=Policy(self.root, dict(rules), protected=("test_*.py",)),
            approve=approve,
            instructions="",
            trace=Trace(quiet=True),
            **kwargs,
        )

    def outputs(self):
        return [i["output"] for i in self.model.seen[-1] if i.get("type") == "function_call_output"]

    def test_offline_demo_fixes_the_project(self):
        verify = make_verifier("python -m unittest", self.root)
        self.assertIsNotNone(verify())
        tests_before = (self.root / "test_cart.py").read_text()
        result = self.agent(DEMO_STEPS, verify=verify).run(DEMO_TASK)
        self.assertEqual(result.stop_reason, "completed")
        self.assertIsNone(verify())
        self.assertEqual((self.root / "test_cart.py").read_text(), tests_before)

    def test_failed_check_goes_back_to_the_model(self):
        answers = iter(["tests are red", None])
        result = self.agent([("done", []), ("really done", [])], verify=lambda: next(answers)).run("x")
        self.assertEqual((result.stop_reason, result.turns), ("completed", 2))
        self.assertIn("tests are red", self.model.seen[1][-1]["content"])

    def test_turn_limit_and_token_budget_stop_the_loop(self):
        loop = [("", [("list_files", {})])] * 5
        self.assertEqual(self.agent(loop, limits=Limits(max_turns=3)).run("x").stop_reason, "max_turns")
        result = self.agent(loop, limits=Limits(token_budget=1)).run("x")
        self.assertEqual((result.stop_reason, result.turns), ("token_budget", 1))

    def test_file_tools_cannot_leave_the_workspace(self):
        (self.root.parent / "secret.txt").write_text("hunter2")
        self.agent(
            [
                (
                    "",
                    [
                        ("read_file", {"path": "../secret.txt"}),
                        ("read_file", {"path": str(self.root.parent / "secret.txt")}),
                        ("write_file", {"path": "../new.txt", "content": "x"}),
                    ],
                ),
                ("ok", []),
            ]
        ).run("x")
        for output in self.outputs():
            self.assertIn("outside the workspace", output)
        self.assertFalse((self.root.parent / "new.txt").exists())

    def test_protected_files_cannot_be_disguised(self):
        before = (self.root / "test_cart.py").read_text()
        paths = ["test_cart.py", "./test_cart.py", "sub/../test_cart.py", "test_cart.py/x/..", "TEST_CART.py"]
        calls = [("write_file", {"path": path, "content": "x"}) for path in paths]
        self.agent([("", calls), ("ok", [])]).run("x")
        for output in self.outputs():
            self.assertIn("protected", output)
        self.assertEqual((self.root / "test_cart.py").read_text(), before)

    def test_ask_and_read_only_modes(self):
        steps = [("", [("write_file", {"path": "new.txt", "content": "hi"})]), ("ok", [])]
        self.agent(steps, ASK_BEFORE_CHANGES, approve=lambda t, a: False).run("x")
        self.assertIn("DENIED", self.outputs()[0])
        self.agent(steps, READ_ONLY, approve=lambda t, a: True).run("x")
        self.assertIn("DENIED", self.outputs()[0])
        self.assertFalse((self.root / "new.txt").exists())
        self.agent(steps, ASK_BEFORE_CHANGES, approve=lambda t, a: True).run("x")
        self.assertTrue((self.root / "new.txt").exists())

    def test_demo_survives_denied_edits(self):
        verify = make_verifier("python -m unittest", self.root)
        result = self.agent(DEMO_STEPS, ASK_BEFORE_CHANGES, verify=verify).run(DEMO_TASK)
        self.assertEqual(result.stop_reason, "script_ended")

    def test_bad_calls_become_messages(self):
        calls = [("nope", {}), ("read_file", {"wrong": "x"}), ("read_file", {"path": "missing.py"})]
        result = self.agent([("", calls), ("ok", [])]).run("x")
        self.assertEqual(result.stop_reason, "completed")
        self.assertTrue(all(output.startswith("ERROR") for output in self.outputs()))

    def test_clearing_keeps_every_call_paired(self):
        steps = [("", [("read_file", {"path": "cart.py"})])] * 8 + [("ok", [])]
        self.agent(steps, limits=Limits(context_limit=1)).run("x")
        last = self.model.seen[-1]
        calls = [i["call_id"] for i in last if i.get("type") == "function_call"]
        results = [i["call_id"] for i in last if i.get("type") == "function_call_output"]
        self.assertEqual(calls, results)
        self.assertEqual(self.outputs().count(CLEARED), 4)
        self.assertEqual(clear_old_outputs(last)[1], 0)

    def test_commands_do_not_receive_the_api_key(self):
        with patch.dict(os.environ, {"OPENAI_token": "sk-a", "OPENAI_API_KEY": "sk-b"}):
            _, output = run_process("python -c 'import os; print(dict(os.environ))'", self.root)
        self.assertNotIn("sk-a", output)
        self.assertNotIn("sk-b", output)

    def test_truncate_keeps_both_ends(self):
        short = truncate("START" + "x" * 1000 + "END", 100)
        self.assertTrue(short.startswith("START") and short.endswith("END"))
        self.assertLess(len(short), 150)


class FakeOpenAI(BaseHTTPRequestHandler):
    """Answers every request with one tool call, in the documented JSON shape."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.sent.append((self.path, body))
        data = json.dumps(
            {
                "id": "resp_1",
                "object": "response",
                "created_at": 0,
                "status": "completed",
                "model": "test-model",
                "output": self.server.output,
                "usage": {
                    "input_tokens": 75,
                    "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                    "output_tokens": 20,
                    "output_tokens_details": {"reasoning_tokens": 10},
                    "total_tokens": 95,
                },
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class OpenAIAdapterTests(unittest.TestCase):
    """Runs the real OpenAI SDK against a local server."""

    def test_round_trip(self):
        output = [
            {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "abc"},
            {
                "type": "function_call",
                "id": "fc_1",
                "call_id": "call_1",
                "name": "read_file",
                "arguments": '{"path": "cart.py"}',
                "status": "completed",
            },
        ]
        server = HTTPServer(("127.0.0.1", 0), FakeOpenAI)
        server.sent, server.output = [], output
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        client = OpenAI(api_key="test", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        self.addCleanup(client.close)
        model = OpenAIModel(client, "test-model")
        schemas = [tool.schema() for tool in build_tools(EXAMPLE).values()]
        reply = model.respond("be nice", [{"role": "user", "content": "hi"}], schemas)
        self.assertEqual(reply.tool_calls[0].name, "read_file")
        self.assertEqual((reply.input_tokens, reply.output_tokens), (75, 20))

        # What the model said must go back unchanged, reasoning included.
        model.respond("be nice", reply.items, schemas)
        path, body = server.sent[1]
        self.assertEqual(path, "/v1/responses")
        self.assertIs(body["store"], False)
        self.assertEqual(body["input"], output)
        self.assertEqual(body["tools"], schemas)


if __name__ == "__main__":
    unittest.main()
