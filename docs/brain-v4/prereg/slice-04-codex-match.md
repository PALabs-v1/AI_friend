# Preregistration: may `gpt-6-luna` stand in for Opus in the slice 4 baseline?

Written and pushed 2026-12-01, before any Codex model call in this harness and before the second Opus run. The first Opus run (the real smoke test) had been run; its per-turn mood changes had not been looked at when this was written (only call counts, statuses and timings). Authority: D-086.

## Question

Aniket: "try the harness with codex and gpt 6 luna, if both are identical then we will use codex it will save the limits". Two different models are very unlikely to give identical numbers, so Aniket chose "within Opus's own spread".

## Runs compared

The same 74 turns in each: arm `current`, seeds 1000 and 1001, the first 37 turns, 1 repeat, one run at a time, on the same machine.

| Name | Model | Note |
|---|---|---|
| O1 | `claude-opus-5-5` | the real smoke test already run at `9b4bb58b` |
| O2 | `claude-opus-5-5` | the same command and code again |
| C | `gpt-6-luna` through the Codex CLI | after the isolation checks below pass |

## Measures

For each turn, the run's mood change (`valence_delta`).

- **Gap** between two runs: the mean over the 74 turns of the absolute difference of their mood changes.
- **Direction** of a turn: up if the change is above 0.01, down if below -0.01, otherwise no change.
- **Agreement** between two runs: the share of the 74 turns with the same direction.

Opus against itself: `gap(O1, O2)` and `agree(O1, O2)`. Codex against Opus: the average of its value against O1 and its value against O2.

## Pass rule

Codex passes only if **both** hold:

1. Codex's gap is at most **1.5 times** `gap(O1, O2)`.
2. Codex's agreement is at least `agree(O1, O2)` **minus 5 percentage points**.

All three runs must be `ok` (every turn's appraisal applied). An invalid run is run once more (D-085); if invalid again, stop and ask. If the two Opus runs give identical mood changes, `gap(O1, O2)` is 0 and only an exact Codex match can pass; the rule is not loosened.

The 0.01 limit and averaging over both Opus runs were set by Claude; the 1.5 times and 5 points were in the option Aniket chose. Nothing here changes after a Codex result is seen.

## What a pass does and does not mean

A pass is a screen on 74 turns of one arm. It does not show that the two models would give the same headline result on the full design. A data set uses one model throughout: if Codex is used, the baseline and the later comparison both run on it, and results are reported as `gpt-6-luna` results. A fail keeps the baseline on Opus.

## Isolation checks before run C

The Codex CLI is an agent. Before run C, checks must show that its calls from this harness cannot run commands or use tools, and load no user settings, rules or instruction files. If they cannot be shown, run C does not start.

## Addendum, 2026-12-01 (D-088): who decides

Added after the Codex run had started, before the comparison was run and before anyone looked at a per-turn mood change from O1, O2 or C. The Codex run's statuses, call counts and timings had been seen. Aniket had said they prefer `gpt-6-luna` for its remaining usage limit.

- **Unchanged:** the runs compared, the measures, both thresholds, the validity rule and the script.
- **Changed:** PASS or FAIL no longer picks the model by itself. Aniket reads the report and decides.
- **Reporting (added by Claude):** the report gives the script's PASS or FAIL as printed. If `gpt-6-luna` is used after a FAIL, the data set's write-up says that it failed this screen.

## Second addendum, 2026-12-01 (D-089): Luna against itself

Written after the FAIL above was known and before the second `gpt-6-luna` run started.

- **Run L2:** the same command and code (`d8c245d3`) as run C, now called L1. The same validity rule, and one rerun of an invalid run (D-085).
- **Main report:** the gap and agreement between L1 and L2, with the definitions above, beside Opus against itself (gap 0.0073, agreement 85.1%). Also the correlation and the number of turns in opposite directions.
- **Also reported:** `slice4_compare` with L2 as the candidate, as printed. It does not replace the verdict for run C.
- **No pass mark** is set for Luna against itself. Aniket reads the report and chooses the model (D-088).
- **Not computed:** the baseline's headline measure.
- **Limit:** one pair of runs per model gives one value of self-agreement for each, with no spread around it.
