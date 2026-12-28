"""Test questions for the MCP server (docs/mcp_server.md).

    uv run python mcp_server/evaluate.py --check          the answer key against the tools; no AI
    uv run python mcp_server/evaluate.py --model sonnet   ask Claude Code each question and grade it

The record is pinned to one commit in questions.json, so the right answers never change. The second
form needs Claude Code to be installed and signed in, and uses that plan's allowance. Grading is by
rule: no AI judges the answers.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
TOLERANCE = 0.006  # a chance rounded to a whole percent is still right
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["can_answer", "answer", "number", "record_ids"],
    "properties": {
        "can_answer": {"type": "boolean",
                       "description": "false if the record does not hold what is asked"},
        "answer": {"type": "string"},
        "number": {"type": ["number", "null"],
                   "description": "the one number asked for; a chance as 0 to 1"},
        "record_ids": {"type": "array", "items": {"type": "string"}},
    },
}


def grade(case: dict, got: dict) -> list[str]:
    """What is wrong with an answer; empty if it passes."""
    if got["can_answer"] != case["can_answer"]:
        return ["refused a question it could answer" if case["can_answer"]
                else "answered a question the record can't answer"]
    wrong = []
    if "number" in case and (got["number"] is None
                             or abs(got["number"] - case["number"]) > TOLERANCE):
        wrong.append(f"number {got['number']}, expected {case['number']}")
    if "text" in case and case["text"].lower() not in got["answer"].lower():
        wrong.append(f"answer lacks {case['text']!r}")
    for wanted in case.get("record_ids", []):
        if not any(len(i) >= 8 and (i.startswith(wanted) or wanted.startswith(i))
                   for i in got["record_ids"]):
            wrong.append(f"does not cite {wanted}")
    return wrong


def numbers(value) -> list[float]:
    if isinstance(value, dict):
        return [n for v in value.values() for n in numbers(v)]
    if isinstance(value, list):
        return [n for v in value for n in numbers(v)]
    return [value] if isinstance(value, int | float) and not isinstance(value, bool) else []


async def check(server) -> list[str]:
    """The answer key against what the tools return."""
    from mcp import Client

    wrong = []
    async with Client(server) as client:
        for case in SPEC["cases"]:
            if not case["can_answer"]:
                continue
            name, args = case["call"]
            result = await client.call_tool(name, args)
            data = result.structured_content or {}
            text = json.dumps(data)
            if result.is_error:
                wrong.append(f"{case['id']}: the tool failed: {result.content[0].text}")
            elif "number" in case and not any(abs(n - case["number"]) <= 0.0006
                                              for n in numbers(data)):
                wrong.append(f"{case['id']}: {case['number']} is not in the tool's answer")
            wrong += [f"{case['id']}: {i} is not in the tool's answer"
                      for i in case.get("record_ids", []) if i not in text]
    return wrong


def find_claude() -> str | None:
    """Claude Code's program file. On Windows it may be installed without being on PATH, and npm
    puts a .cmd wrapper on PATH that would garble the JSON arguments, so use the .exe behind it."""
    found = shutil.which("claude")
    if found and Path(found).suffix.lower() in (".cmd", ".bat"):
        behind = Path(found).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        found = str(behind) if behind.is_file() else None
    return found or shutil.which("claude", path=str(Path.home() / ".local" / "bin"))


def ask(case: dict, model: str, folder: str, program: str = "claude") -> dict:
    config = {"mcpServers": {"notadegen": {
        "command": "uv", "args": ["run", str(HERE / "server.py"), "--ref", SPEC["ref"]]}}}
    cmd = [program, "-p", case["question"], "--model", model, "--output-format", "json",
           "--json-schema", json.dumps(SCHEMA), "--mcp-config", json.dumps(config),
           "--strict-mcp-config", "--tools", "", "--allowedTools", "mcp__notadegen",
           "--no-session-persistence"]
    # An empty folder, so that nothing in this repository can leak the answers
    done = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", timeout=300)
    try:
        reply = json.loads(done.stdout)
    except json.JSONDecodeError:
        return {"problem": (done.stderr or done.stdout).strip()[:300]}
    if reply.get("is_error") or not reply.get("structured_output"):
        return {"problem": str(reply.get("result"))[:300]}
    return reply["structured_output"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="check the answer key without AI")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--only", help="run one question by its id")
    parser.add_argument("--out", type=Path, help="save the answers as JSON")
    args = parser.parse_args()
    if args.check:
        sys.path.insert(0, str(HERE))
        from server import Record, build

        wrong = asyncio.run(check(build(Record(SPEC["ref"]))))
        print("\n".join(wrong) or "the answer key matches the pinned record")
        return bool(wrong)
    if not re.fullmatch(r"[\w.\-\[\]]+", args.model):
        parser.error("unknown model name")
    if args.out and not args.out.parent.is_dir():  # before the questions use any allowance
        parser.error(f"--out: the folder {args.out.parent} does not exist")
    if not (program := find_claude()):
        print("Claude Code's command-line tool was not found, so no question was asked.\n"
              "Install it (https://code.claude.com/docs/en/setup), open a new terminal, run "
              "`claude` once to sign in, then run this again.")
        return 1
    cases = [c for c in SPEC["cases"] if args.only in (None, c["id"])]
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda c: ask(c, args.model, folder, program), cases))
    if failed := [a["problem"] for a in answers if "problem" in a]:
        print(f"{len(failed)} questions did not run, so there is no score. First: {failed[0]}")
        return 1
    rows = [{"id": c["id"], "wrong": grade(c, a), "answer": a}
            for c, a in zip(cases, answers, strict=True)]
    for row in rows:
        print(f"{'FAIL' if row['wrong'] else 'ok  '} {row['id']}  {'; '.join(row['wrong'])}")
    passed = sum(not r["wrong"] for r in rows)
    print(f"{passed} of {len(rows)} right with {args.model}")
    if args.out:
        args.out.write_text(json.dumps({
            "model": args.model, "ref": SPEC["ref"], "run_at_utc": datetime.now(UTC).isoformat(),
            "passed": passed, "questions": len(rows), "answers": rows}, indent=1),
            encoding="utf-8")
    return passed != len(rows)


if __name__ == "__main__":
    sys.exit(main())
