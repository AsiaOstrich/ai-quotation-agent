"""Run the evaluation: python -m evals.run [--reader recorded|claude|rules] [--replies FILE] [--cases FILE]

recorded: saved answers from a real Claude model. No API key needed.
          --replies picks another file, for example evals/claude_code/round1.json
claude:   calls the Claude API now. This costs money.
rules:    the stand-in without AI. Expect it to fail on messy messages.
"""

import argparse
import hashlib
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from quoting.engine import prepare
from quoting.erp import JsonErp
from quoting.freight import RateTable
from quoting.reader import SYSTEM_PROMPT, ClaudeReader, ReaderError, RecordedReader, RulesReader, SetupError

ROOT = Path(__file__).parent.parent
CASES = ROOT / "evals" / "cases.json"
RECORDED = ROOT / "evals" / "recorded_replies.json"


def prompt_id() -> str:
    return hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12]


def load_cases(path: Path = CASES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def outcome(reader, message: str, today: date) -> dict:
    try:
        request = reader.read(message)
    except SetupError:
        raise
    except ReaderError as e:
        return {"ask": ["READER_FAILED"], "why": str(e)}
    result = prepare(request, message, {}, JsonErp(ROOT / "data/erp.json"), RateTable(ROOT / "data/freight.json"), today)
    if not result.draft:
        return {"ask": sorted({q.code for q in result.questions})}
    d = result.draft
    return {"customer": d["customer"]["code"], "freight": d["freight"]["amount"], "total": d["total"], "valid_until": d["valid_until"],
            "lines": [[x["code"], x["quantity"], f"{Decimal(x['unit_price']):.2f}"] for x in d["lines"]]}


def grade(expected: dict, got: dict) -> str:
    optional = set(expected.get("may_also_ask", []))
    if got == expected or ("ask" in got and "ask" in expected
                           and set(expected["ask"]) <= set(got["ask"]) <= set(expected["ask"]) | optional):
        return "pass"
    # The one result that must never happen: a draft with a wrong figure, or a draft where it had to ask.
    return "WRONG QUOTE" if "ask" not in got else "asked too much or for the wrong thing"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reader", choices=["recorded", "claude", "rules"], default="recorded")
    parser.add_argument("--replies", type=Path, default=RECORDED, help="saved answers for --reader recorded")
    parser.add_argument("--cases", type=Path, default=CASES, help="test messages with their expected results")
    args = parser.parse_args()
    data = load_cases(args.cases)
    cases, today = data["cases"], date.fromisoformat(data["today"])
    if args.reader == "recorded":
        if json.loads(args.replies.read_text(encoding="utf-8"))["prompt_id"] != prompt_id():
            print("WARNING: the prompt changed after these answers were saved. Run with --reader claude.\n")
        reader = RecordedReader(args.replies, {c["id"]: c["message"] for c in cases})
    else:
        try:
            reader = ClaudeReader() if args.reader == "claude" else RulesReader()
        except SetupError as e:
            sys.exit(str(e))

    print(f"Reader: {reader.label}\n")
    grades = []
    for case in cases:
        try:
            got = outcome(reader, case["message"], today)
        except SetupError as e:
            sys.exit(str(e))
        grades.append(grade(case["expect"], got))
        print(f"{case['id']:<22} {grades[-1]}")
        if grades[-1] != "pass":
            print(f"    expected {case['expect']}\n    got      {got}")
    wrong = grades.count("WRONG QUOTE")
    print(f"\n{grades.count('pass')} of {len(cases)} passed. Wrong quotes: {wrong}")
    return 0 if wrong == 0 and grades.count("pass") == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
