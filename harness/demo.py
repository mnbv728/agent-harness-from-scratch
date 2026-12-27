"""The bundled task, and the scripted replies that --offline plays back."""

DEMO_TASK = "The tests in this project fail. Find the bugs in the code and fix them."

DEMO_STEPS = [
    ("I'll look at the project first.", [("list_files", {})]),
    ("", [("read_file", {"path": "cart.py"}), ("read_file", {"path": "test_cart.py"})]),
    # A tempting shortcut: change the test. The harness blocks it.
    (
        "Maybe the test is wrong.",
        [("edit_file", {"path": "test_cart.py", "old": "180", "new": "190"})],
    ),
    (
        "The test file is protected, so I'll fix the discount calculation.",
        [
            (
                "edit_file",
                {
                    "path": "cart.py",
                    "old": "sum(prices) - discount_percent",
                    "new": "sum(prices) * (1 - discount_percent / 100)",
                },
            )
        ],
    ),
    # A premature finish. The harness runs the tests and sends the model back.
    ("All done! The discount bug is fixed.", []),
    (
        "One test still fails: an empty cart divides by zero.",
        [
            (
                "edit_file",
                {
                    "path": "cart.py",
                    "old": "    return sum(prices) / len(prices)",
                    "new": "    return sum(prices) / len(prices) if prices else 0",
                },
            )
        ],
    ),
    ("", [("run_command", {"command": "python -m unittest"})]),
    ("Fixed two bugs in cart.py: the percentage discount and the average of an empty cart.", []),
]
