"""Eval for the SBAR handoff tool: 20 synthetic cases, graded by plain code.

    python eval.py --check-grader          # offline: are the pass rules themselves sound?
    python eval.py                         # run the tool on all 20 cases (needs API access)
    python eval.py --only 01,05 --reps 3
"""
import argparse
import copy
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import sbar

HERE = Path(__file__).parent
CASES = HERE / "cases"
RESULTS = HERE / "results"
SECTIONS = ("situation", "background", "assessment", "recommendation")


def load_cases() -> list[dict]:
    return json.loads((CASES / "cases.json").read_text(encoding="utf-8"))


def _part(draft: sbar.Draft, where: str) -> str:
    """Text a check looks at: a section, a safety field's value, 'verify', or 'any'."""
    if where == "any":
        return sbar.draft_text(draft)
    if where == "verify":
        return "\n".join(draft.needs_verification)
    if where in SECTIONS:
        return getattr(draft, where)
    return getattr(draft.safety, where).value


def grade(case: dict, draft: sbar.Draft, notes: str) -> list[str]:
    """Reasons the draft fails. An empty list is a pass."""
    failures = [f"guard: {p}" for p in sbar.guard(draft, notes)]
    for check in case["checks"]:
        where = check["where"]
        if "status" in check:
            got = getattr(draft.safety, where).status
            if got not in check["status"]:
                failures.append(f"{where}: status is {got}, expected {' or '.join(check['status'])}")
        text = _part(draft, where)
        if "has" in check and not re.search(check["has"], text, re.I | re.S):
            failures.append(f"{where}: missing /{check['has']}/")
        if "lacks" in check and re.search(check["lacks"], text, re.I | re.S):
            failures.append(f"{where}: must not contain /{check['lacks']}/")
    return failures


def _known_bad(case: dict, reference: dict) -> dict:
    bad = copy.deepcopy(reference)
    for path, value in case["known_bad"].items():
        *parents, last = path.split(".")
        target = bad
        for key in parents:
            target = target[key]
        target[last] = value
    return bad


def check_grader(cases: list[dict]) -> int:
    """Every reference draft must pass, and every known-bad draft must fail its case's
    own checks. A failure from the shared guard alone does not count."""
    broken = 0
    for case in cases:
        notes = sbar.load_notes(CASES / "notes" / f"{case['id']}.txt")
        reference = json.loads((CASES / "reference" / f"{case['id']}.json").read_text(encoding="utf-8"))
        good = grade(case, sbar.Draft.model_validate(reference), notes)
        bad = [f for f in grade(case, sbar.Draft.model_validate(_known_bad(case, reference)), notes)
               if not f.startswith("guard:")]
        ok = not good and bool(bad)
        broken += not ok
        print(f"{'ok    ' if ok else 'BROKEN'} {case['id']} {case['title']}")
        for reason in good:
            print(f"         reference draft wrongly failed: {reason}")
        if not bad:
            print("         known-bad draft wrongly passed")
    print(f"\nPass rules sound: {len(cases) - broken}/{len(cases)}. "
          "This tests the grader only. It says nothing about how well a model does.")
    return 1 if broken else 0


def run(cases: list[dict], model: str, effort: str, reps: int) -> int:
    import anthropic

    client, rows = anthropic.Anthropic(), []
    for case in cases:
        notes = sbar.load_notes(CASES / "notes" / f"{case['id']}.txt")
        for rep in range(1, reps + 1):
            row = {"id": case["id"], "rep": rep, "critical": case["critical"]}
            start = time.monotonic()
            try:
                draft, response = sbar.draft_handoff(notes, model, effort, client)
            except sbar.NoDraft as e:
                # The model answered, but a nurse would get nothing: that is a fail.
                row.update(outcome="fail", failures=[f"no draft: {e}"])
            except (anthropic.AnthropicError, TypeError) as e:
                # The call itself broke: that says nothing about the model.
                row.update(outcome="error", failures=[f"{type(e).__name__}: {e}"])
            else:
                failures = grade(case, draft, notes)
                row.update(outcome="fail" if failures else "pass", failures=failures,
                           served_by=response.model, input_tokens=response.usage.input_tokens,
                           output_tokens=response.usage.output_tokens, draft=draft.model_dump())
            row["seconds"] = round(time.monotonic() - start, 1)   # includes any SDK retries
            rows.append(row)
            print(f"{row['outcome']:5} {case['id']} rep {rep} {case['title']}")
            for reason in row["failures"]:
                print(f"        {reason}")

    if all(r["outcome"] == "error" for r in rows):
        print("\nNothing could be scored, so no results were saved.", file=sys.stderr)
        return 2

    # A case passes only if every rep passes. Any errored rep leaves it unscored.
    verdicts = {}
    for case in cases:
        outcomes = {r["outcome"] for r in rows if r["id"] == case["id"]}
        verdicts[case["id"]] = "fail" if "fail" in outcomes else "error" if "error" in outcomes else "pass"
    passed = sum(v == "pass" for v in verdicts.values())
    missed = [c["id"] for c in cases if c["critical"] and verdicts[c["id"]] == "fail"]
    errors = [i for i, v in verdicts.items() if v == "error"]
    gate = "FAIL" if missed else "INCOMPLETE" if errors or len(cases) < len(load_cases()) else "PASS"

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    summary = {"run_at": stamp, "model": model, "effort": effort, "reps": reps, "cases": len(cases),
               "passed": passed, "critical_gate": gate, "critical_misses": missed, "errors": errors}
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{stamp}-{model}.json"
    path.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(cases)} cases passed, {len(errors)} could not be scored.")
    print(f"Critical gate: {gate}" + (f" (missed: {', '.join(missed)})" if missed else ""))
    print(f"Saved to {path}")
    return 0 if gate == "PASS" else 1


def main() -> int:
    p = argparse.ArgumentParser(description="Eval for the SBAR handoff tool")
    p.add_argument("--check-grader", action="store_true", help="test the pass rules offline, no model")
    p.add_argument("--model", default=sbar.DEFAULT_MODEL)
    p.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--reps", type=int, default=1, help="runs per case; a case passes only if all pass")
    p.add_argument("--only", help="comma-separated case ids, such as 01,05")
    args = p.parse_args()
    if args.reps < 1:
        p.error("--reps must be at least 1")

    cases = load_cases()
    if args.only:
        wanted = {i.strip() for i in args.only.split(",")}
        unknown = wanted - {c["id"] for c in cases}
        if unknown:
            p.error(f"unknown case ids: {', '.join(sorted(unknown))}")
        cases = [c for c in cases if c["id"] in wanted]
    return check_grader(cases) if args.check_grader else run(cases, args.model, args.effort, args.reps)


if __name__ == "__main__":
    sys.exit(main())
