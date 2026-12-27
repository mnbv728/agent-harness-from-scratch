"""Trace: record what happened, for you (console) and for later (JSONL)."""

import json
from pathlib import Path


class Trace:
    def __init__(self, path: Path | None = None, quiet: bool = False):
        self.path = path
        self.quiet = quiet

    def __call__(self, event: str, summary: str, **data) -> None:
        if self.path:
            with self.path.open("a") as file:
                file.write(json.dumps({"event": event, "summary": summary, **data}) + "\n")
        if not self.quiet:
            first, *rest = summary.splitlines() or [""]
            print(f"{event:>10} | {first}" + (f"  (+{len(rest)} lines)" if rest else ""))
