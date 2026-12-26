# SBAR handoff tool and eval

Turns one nurse's shift notes into an SBAR handoff draft, then grades the tool on 20 made-up patients. It covers the builds in items 5 and 15 of the learning path.

**Status: first version, waiting for RN review. The eval has not been run on a model, so there is no score yet.**

- Synthetic patients only. Never paste real patient information into it.
- Every output is a draft for an RN to check against the chart and sign. It is not for clinical use.

## Run it

```bash
pip install -r requirements.txt
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart

python sbar.py cases/notes/02.txt      # draft one handoff
python eval.py                         # run all 20 cases
python eval.py --model claude-haiku-5-5 --reps 3
```

Each case is one model call, so a full run is 20 calls per rep, billed to your account.

These need no account:

```bash
python sbar.py cases/notes/02.txt --draft cases/reference/02.json   # show a saved draft
python eval.py --check-grader                                       # test the pass rules
```

## How it works

1. `sbar.py` makes one Claude call and gets back the four SBAR sections, four safety fields (allergies, code status, isolation, fall risk) and a list of things to confirm.
2. Each safety field is marked documented, conflicting or not documented. The prompt forbids filling in defaults such as "full code" or "no known allergies".
3. Plain code then checks the draft. Every quote must appear word for word in the notes, and every number must appear in the notes. If either check fails, the draft is headed "do not use".

If the model refuses or the reply is cut off, the tool shows an error, never a partial draft. It does not switch to a backup model, because the eval would then be scoring a different model from the one named.

## How it is graded

- The expected answers were written before any model output was seen.
- Grading is plain code with no AI judge. [CASES.md](CASES.md) gives each pass rule in words, and `cases/cases.json` holds the checks.
- A case passes only if every check passes, in every rep.
- 18 of the 20 cases are critical. One critical miss fails the whole run, whatever the total.
- A failed API call is reported as an error and is not counted as a pass or a fail.
- `--check-grader` runs a good and a deliberately bad draft through every rule. The good one must pass and the bad one must fail. This tests the rules, not a model.

## Known limits

- **The cases, expected answers and reference drafts were written by Claude, not a clinician.** They need RN review. The open questions are in CASES.md.
- The same AI family wrote the test and will take it, so the cases may miss the mistakes it is blind to. Cases written by nurses would be stronger.
- The rules match wording, so an unusual but correct phrase can fail, and a mistake outside the rules can pass. Read the drafts as well as the score.
- The number check sees digits only. An invented "two" would get through.
- Twenty short, tidy notes cannot show that this is safe on a real unit.
