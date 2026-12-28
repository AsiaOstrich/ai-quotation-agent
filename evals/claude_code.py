"""Read every test message with Claude Code, one new session each: python -m evals.claude_code OUTPUT.json

No API key needed, but it uses your Claude Code account. It only saves the answers.
Grade them afterwards with: python -m evals.run --replies OUTPUT.json

Each session starts in an empty folder with no file, web or shell tools. It gets the prompt,
the answer format and one message. It never gets the case name or the expected result.
Only a failed call is tried again. A wrong or unusable answer is kept as it is.
"""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from evals.run import CASES, load_cases, prompt_id
from quoting.reader import SYSTEM_PROMPT, QuoteRequest

TRIES = 3


def command(model: str, effort: str) -> list[str]:
    return ["claude", "-p", "--model", model, "--effort", effort, "--system-prompt", SYSTEM_PROMPT,
            "--json-schema", json.dumps(QuoteRequest.model_json_schema()), "--tools", "", "--safe-mode",
            "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence", "--output-format", "json"]


def ask(message: str, model: str, effort: str) -> dict:
    """One message, one new session. Returns the reply, or the reason there is none."""
    problem = ""
    for attempt in range(1, TRIES + 1):
        if attempt > 1:
            time.sleep(5 * attempt)
        with tempfile.TemporaryDirectory() as empty:
            try:
                done = subprocess.run(command(model, effort), input=message, capture_output=True,
                                      encoding="utf-8", cwd=empty, timeout=300)
                result = json.loads(done.stdout)
            except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
                problem = type(e).__name__
                continue
        if result.get("api_error_status") or result.get("subtype") == "error_during_execution":
            problem = f"call failed: {result.get('api_error_status') or result['subtype']}"
            continue
        out = {"attempts": attempt, "turns": result.get("num_turns"), "models": sorted(result.get("modelUsage", {})),
               "usd": result.get("total_cost_usd", 0), "seconds": result.get("duration_ms", 0) / 1000}
        try:
            QuoteRequest.model_validate(result.get("structured_output"))
        except ValidationError:
            return out | {"error": f"no usable answer: {result.get('subtype')}"}
        return out | {"reply": result["structured_output"]}
    return {"attempts": TRIES, "error": problem, "call_failed": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--model", default="claude-opus-5-6")
    parser.add_argument("--effort", default="high")
    parser.add_argument("--parallel", type=int, default=4)
    args = parser.parse_args()
    if args.output.exists():
        sys.exit(f"{args.output} exists. Saved answers are never overwritten.")

    cases = load_cases(args.cases)["cases"]
    version = subprocess.run(["claude", "--version"], capture_output=True, encoding="utf-8", check=True).stdout.strip()
    with ThreadPoolExecutor(args.parallel) as pool:
        results = dict(zip([c["id"] for c in cases],
                           pool.map(lambda c: ask(c["message"], args.model, args.effort), cases)))
    if failed := [k for k, r in results.items() if r.get("call_failed")]:
        sys.exit(f"Nothing saved. These calls failed {TRIES} times: {', '.join(failed)}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "note": "Answers read by Claude Code, one new session for each message. Not through the API code in this repository.",
        "date": date.today().isoformat(),
        "model": sorted({m for r in results.values() for m in r["models"]}),
        "effort": args.effort,
        "claude_code": version,
        "prompt_id": prompt_id(),
        "extra_attempts": sum(r["attempts"] - 1 for r in results.values()),
        "list_price_usd": round(sum(r["usd"] for r in results.values()), 2),
        "seconds_per_message": round(sum(r["seconds"] for r in results.values()) / len(results), 1),
        "turns": {k: r["turns"] for k, r in results.items() if r["turns"] != 2},
        "errors": {k: r["error"] for k, r in results.items() if "error" in r},
        "replies": {k: r["reply"] for k, r in results.items() if "reply" in r},
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Saved {len(results)} answers to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
