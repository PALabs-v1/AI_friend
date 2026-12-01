# Slice 4 baseline harness review

Reviewed 2026-12-01 against [`prereg/slice-04.md`](../../../prereg/slice-04.md), [`prereg/slice-04-seeds.md`](../../../prereg/slice-04-seeds.md) and D-048, D-050, D-054, D-055.

**Update 2026-12-01:** the faults below are fixed in code and checked offline. See [Fix status](#fix-status-2026-12-01) at the end and [`HARNESS.md`](HARNESS.md). The sections before it describe the harness as preserved at `9adf7ca7`.

## Verdict: do not run it yet

A run with this code could lose whole runs, score failed appraisals as good data, and keep bad runs on resume. Its numbers could not be trusted, and the approved design is about 12,300 Opus calls.

No model was called for this review. Every experiment used a fake model, with the CLI setting pointed at a stand-in script that logs any call. It logged none.

## What was preserved

The five files came from the untracked contents of `.claude/worktrees/agent-adab96b2975adf663` (base `2fd35872`). Four are byte-identical copies. The repository's end-of-file hook added one final newline to `smoke_summary.json`; its JSON is unchanged. That worktree was not changed.

| File | SHA-256 of the original (first 16) |
|---|---|
| `backend/evals/brainbench/baseline/slice4_baseline.py` | `2db8c6f8205cdcc6` |
| `backend/evals/brainbench/baseline/slice4_labels.py` | `bdc01e5a6e5634d8` |
| `docs/brain-v4/prereg/slice-04-seeds.md` | `17dc021691ff0e3e` |
| `docs/brain-v4/results/slice-04/baseline/README.md` | `f06b970e750a043c` |
| `docs/brain-v4/results/slice-04/baseline/smoke_summary.json` | `11986d364696517c` |

The [harness README](README.md) is kept as written. **Its run commands must not be used yet.** It is also out of date: it says D-050 is missing from that worktree's log, and its commands point at that worktree. The raw smoke files it cites in `/tmp/slice4-baseline/` no longer exist, so the smoke figures cannot be rechecked.

The harness appears to predate D-054 and D-055. Its files were last written at 12:19 on 2026-10-30 and the commit that added D-055 is stamped 12:32. D-055 describes counted retries; this code has none, and its README says it added none. No later copy was found under `~/Projects/PALabs`, `~/.claude-worktrees`, Git history (`git log --all`) or the two stashes.

## Blockers

### B1. A turn that stores a memory kills the whole run
The harness points the embedding service at a closed port. Any turn labelled `REMEMBER` then fails to save, the turn returns an error, the suite raises, and the run keeps **0 of 60 turns** after spending its calls.

| Settings | Fake model's label | Failed runs, of 10 (2 arms, 5 seeds, 1 repeat) |
|---|---|---|
| Local `.env` (model classification off) | not asked | 4 |
| Code defaults | `CHAT` | 0 |

The four failures: `current/1000` turn `u0000032`, `current/1001` `u0000007`, `shuffled/1000` `u0000036`, `shuffled/1001` `u0000019`. With model classification off, the [keyword rule](../../../../../backend/app/cognitive/decision.py#L673) is final, so these fail whatever model is used. On code defaults it depends on how the real model labels each turn, which is unknown. The smoke test stopped at turn 10, before seed 1000's first failure.

### B2. A failed semantic appraisal looks like a success
On failure the client [returns error text](../../../../../backend/app/llm/claude_code_client.py#L147). The appraisal finds no JSON and [returns the old mood](../../../../../backend/app/cognitive/appraisal.py#L502) without logging. With every appraisal call failing, the suite marked **8 of 8 turns completed** and the run `ok`. An unparsable reply can take the same path. So D-055's "mark the run invalid" cannot rest on `system2_completed`. The harness must record the outcome of each appraisal call itself, including whether the reply parsed.

### B3. No retry (D-055)
After one failed appraisal call, three turns still made three appraisal calls. D-055 requires at most two retries, each recorded, and the retry count in the report.

### B4. No usage-limit stop, and resume keeps bad runs (D-054)
With every call failing, both runs were saved as `ok` (28 of 28 calls failed). Resuming then made **0 calls**, because any existing run file counts as done, including failed ones. The harness also cannot read a usage-limit message: on a nonzero exit the client logs stderr (nothing for streaming) and drops stdout. D-055 keeps the product client unchanged, so the harness needs its own capture. Whether the CLI prints that message on stdout or stderr is not verified.

### B5. Parallel runs break the offline guards (D-054 asks for 4 to 6)
Each run patches the same global settings. With four runs in parallel, calls saw the real embedding URL and an unpatched persona-file lookup (7 of 75 calls in the trial reported here; the count varies from run to run), and the URL was left patched afterwards. Running each run in its own process would remove this.

### B6. `system2_completed` is unreliable
The suite adds its failure watcher to loggers all runs share, and only [after the turn's output is consumed](../../../../../backend/evals/brainbench/affect_suite.py#L143).
- A healthy run flagged 0 of 6 turns alone and **2 of 6** beside a failing run.
- A run whose appraisal failed on all six turns flagged only **5 of 6** when alone. A likely cause is that the task finished before the watcher was attached; that cause is not proven.

### B7. Settings and flags are not pinned
The harness reads whatever `.env` is found from where it runs. From `main`, **16 of 147** settings differ from code defaults, including `LLM_INTENT_CLASSIFICATION_ENABLED` (off), `LLM_FAST_MODEL`, `REFLECTION_MIN_INTERVAL_SECONDS`, `BIOGRAPHY_PATH` and `PERSONA_PROFILE_PATH`. The smoke test ran in a worktree with no `.env`. With `AFFECT_USER_INPUT_ENABLED` forced on, the arm labelled `current` still ran (it records the flag but does not refuse).

On personal data: in 36 prompts from 12 turns with the local `.env`, no line of 40 or more characters from the configured biography or persona file appeared. This is a small check with no positive control. The harness guards only the persona-file lookup, and failed prompts are saved in raw logs, so the run should pin its settings.

## Other problems

| # | Problem |
|---|---|
| M1 | `summarize` pools a repeat that is missing a seed without saying so. A half-written run file makes it raise `JSONDecodeError`, and run files are not written atomically. |
| M2 | Only `current` and `shuffled` exist. The pass rule also needs the winner and the winner's own shuffled control. |
| M3 | The harness has no tests. Its README says `summarize` was never run on a full data set. On fake data with all seeds it produced both arms and the comparison fields. |
| m1 | A seed outside 1000 to 1004 silently gets the first archetype. |
| m2 | The model probe runs once, is not rechecked on resume, and a failed probe does not stop the run. |

## What checked out

- The harness imports and runs against current `main` with a healthy fake model.
- The seed table reproduces on current code: 35 positive and 11 negative oracle turns, with the same per-seed counts.
- By code reading, the shuffle matches the seed file: text moves, while labels, ids and timestamps stay.
- By code reading, the noise band (largest pairwise gap), the void limit (above 0.165 on either arm) and pooling by repeat match the protocol.

### Is current `main`, flags off, still the `current` arm?
The plan defines it as `main` at `a40f9edc`. Slices 4, 4b, 5, 10a and the CI refactors have landed since. On code defaults, with the same fake model, over the **360 turns** of the six runs that completed, the per-turn mood change **differed on 0 turns**. Two runs of `main` also differed on 0. Prompt and call-count differences between the versions were about as large as between the two `main` runs. For `a40f9edc`, a copy of the harness read the not-yet-existing flag as off; nothing else changed.

Limits: the fake model's replies are not a real model's, and the four failing runs gave no turns. This does not prove identical behavior.

## Cost

The only real-model figure is the smoke test: 4.1 calls per turn, so about **12,300 calls** and 7.9 hours one at a time for `current` plus `shuffled`. Retries add to that. The later comparison (winner plus its own shuffled control) is a second set of the same size, so about **24,600** in all before retries. The fake model on code defaults made 4.6 calls per completed turn, which is not a substitute for a real measurement.

## Before any model run

Needs no decision: fix B2, B3, B4, B6 and M1, run each run in its own process (B5), assert the flags, add tests that reproduce each fault with a fake model, and then do a small real-model smoke test (with Aniket's go-ahead) that passes turn 36 on seeds 1000 and 1001.

Needs Aniket (open in the decision log):

| Decision | Recommendation |
|---|---|
| **D-077** Which settings the run uses | Pin code defaults and ignore `.env`. The smoke test ran this way. |
| **D-078** How memory writes work during the run | A fixed offline stand-in embedder inside the harness. It is repeatable and needs no service, but retrieval then differs from a real embedder. |
| **D-079** Whether `main` with flags off counts as the `current` arm | Yes, with the comparison above recorded as its limit. The plan's "record the baseline before any code change" can no longer be met literally. |

## How this was checked

1. Read all five files, both preregistrations, the client, the appraisal, the suite's replay loop and the service builder.
2. Ran offline experiments with the fake model for B1 to B7, M1 to M3 and the arm comparison.
3. Reruns after finding faults in the review's own setup: a logging level of `CRITICAL` hid the errors the suite watches for, and an early version comparison read `.env` on one side only. Both were fixed and the affected experiments rerun; only the corrected results appear here. The settings comparison was checked against one setting known to differ.

The experiment scripts were kept in the session scratchpad and are **not committed**, so these results cannot be rerun from the repository. Each blocker's fix should add the matching test.

## Fix status (2026-12-01)

Aniket approved D-077 to D-079 as recommended and asked for the fix. **No real model was called**; every check used a stand-in for the `claude` command. Tests are in `backend/tests/test_slice4_baseline.py`. **The fix has not been reviewed independently:** a critic pass was stopped at Aniket's request before it reported.

| # | Fix |
|---|---|
| B1 | Fixed stand-in embedder in the harness (D-078). A 50-run, 3,000-turn offline trial with every turn labelled `REMEMBER` lost no run. |
| B2 | The harness records whether each turn's appraisal applied a parsed reading. A turn where it never did makes the run `invalid`. |
| B3 | At most 2 retries, each attempt recorded; the summary reports the count. |
| B4 | The harness captures the CLI's stdout, stderr and stream. A usage-limit message stops the job; so do 3 calls in a row that fail every attempt. Resume repeats aborted and failed runs and keeps the old files. Where the real CLI prints that message is still not verified. |
| B5 | One process per run. |
| B6 | Scoring no longer uses `system2_completed`. The shared suite code is unchanged. |
| B7 | Code defaults are pinned, `.env` is ignored, and a run refuses if a slice flag differs from its arm (D-077). |
| M1 | Only complete repeats are pooled and the rest are listed. Run files are written atomically. |
| M2 | `winner` and `winner_shuffled` arms added. |
| M3 | Tests added. |
| m1 | An unregistered seed is refused. |
| m2 | The probe runs on every `run`, including a resume, and a failed probe starts nothing. |

Two faults the review missed, found while fixing, also fixed and tested:

| # | Fault | Fix |
|---|---|---|
| F1 | A run connected to Qdrant on `127.0.0.1:6333` while building its memory store. With a Qdrant running, it would have checked for the `ai_friend_memories` collection and created it if missing (from the code; no Qdrant was running to observe). | The run process refuses all IP connections. |
| F2 | The first version of the fix guarded only the manifest. A run file from other code, copied in or left after the manifest was removed, would have been kept and pooled. | Each finished run file must match the manifest, on resume and in the summary. |

What is still open is listed in [`HARNESS.md`](HARNESS.md#not-verified). Before a full run: the real smoke test there (approved, D-082, to start on Aniket's word). D-080 is resolved.
