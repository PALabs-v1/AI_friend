# Slice 4 model-backed baseline: STOPPED at the budget gate

> **The baseline has since been run: see [`RESULTS.md`](RESULTS.md) (2026-12-03).**
>
> **Historical record from 2026-10-30. Do not run the commands below.** The harness was fixed on 2026-12-01: use [`HARNESS.md`](HARNESS.md). The findings are in [`REVIEW.md`](REVIEW.md).

Written for Aniket, 2026-10-30. Status: **no baseline numbers exist.** The smoke test projected 12,300 model calls and 7.9 hours for the pre-registered design, against caps of 600 calls and 3 hours, so the full run was not started (instruction from the task: stop and report). Seeds and protocol are fixed in `prereg/slice-04-seeds.md`. Raw smoke files are in `/tmp/slice4-baseline/` (not in the repo); the compact summary is `smoke_summary.json` beside this file.

## What the smoke test measured

Seed 1000 (steady_professional), repeat 0, current arm (`AFFECT_USER_INPUT_ENABLED` off), `run_affect_suite` through `ClaudeCodeClient`, model pinned to `claude-opus-5-5` (the CLI's frontier alias; `fable` returned an API error here, the CLI default is `claude-sonnet-5-5`).

| Smoke | Turns | Model calls | Failed calls | Wall | Calls/turn | s/turn |
|---|---|---|---|---|---|---|
| 1 (wrong model routing, discarded) | 10 | 44 | 44 | 62 s | 4.4 | n/a |
| 2 | 10 | 41 | 6 | 93 s | 4.1 | 9.3 |
| 3 | 6 | 25 | 3 | 58 s | 4.2 | 9.7 |

Calls per turn, from smoke 2: 24 `INTERPRETATION` (2.4 per turn: includes the semantic appraisal and the relationship/trait review), 10 `REALIZATION` (the reply, 1 per turn), 4 `EVALUATION`, 3 `COMPRESSION`. Mean call time 4.9 s.

## Projection

2 arms x 5 seeds x 5 repeats = 50 runs. 60 turns each = 3,000 turn replays.

- Calls: 3,000 x 4.1 = **about 12,300** (cap 600).
- Wall, sequential: 3,000 x 9.5 s = **about 7.9 h** (cap 3 h). With 6 concurrent runs about 1.3 h if the CLI tolerates it; untested.
- Fitting 600 calls would leave 12 calls per run, about 3 turns. That cannot hold both a positive and a negative oracle turn per seed. No design inside the caps measures this headline.

## Two harness findings (both fixed or recorded, neither hidden)

1. **Wrong model routing (fixed in the harness).** The pipeline's roles pass Ollama model names (`llama3.2:3b`) as the `model` argument on every call. `ClaudeCodeClient` forwards it to the CLI, which exits 1. The first smoke failed 44 of 44 calls this way. `CountingClient` in `slice4_baseline.py` now pins every role to `claude-opus-5-5` and records the name the caller asked for. Product code under `backend/app/` is untouched. Any later model-backed slice run through this client needs the same pin, or it measures nothing.
2. **Intermittent transport failures (open, 9 of 66 real calls, 14%).** The failed calls returned in 1 to 2 s with exit code 1 and empty stderr. Replaying three failed prompts: two succeeded; one exited 1 with stdout `API Error: Unable to connect to API: Self-signed certificate detected (SELF_SIGNED_CERT_IN_CHAIN)`. So the failure is the CLI's connection (a TLS-inspecting proxy or similar on this network), not the prompts. `ClaudeCodeClient` throws the stdout away on a nonzero exit, so the reason never reaches its log; it returns "Error generating response." and the pipeline carries on. For this measure that matters: a failed semantic-appraisal call leaves mood unmoved by System 2 on that turn, and the suite's `system2_completed` flag only catches it when the appraisal helper logs its own failure (smoke 2 showed all 10 turns as completed even though 3 INTERPRETATION calls failed; those were other interpretation calls, so the flag is not proof the appraisal call landed). A 14% silent failure rate is on the order of the noise band the void rule allows, so it would contaminate the baseline.

## Provenance

The probe call reports `modelUsage` keys `claude-haiku-5-5` and `claude-opus-5-5` for a single request pinned to opus; the CLI makes a small side call on a haiku model that the client cannot suppress. Per-call model ids as reported by the CLI are not available from `ClaudeCodeClient` (it reads plain text output); each call record carries the requested id, role, kind, seed, repeat, arm, turn and duration, and the run-level probe carries the reported ids. Temperature is not settable (no flag in the CLI, `options_override` ignored by the client), so D-048's "lowest temperature the client allows" is the CLI default.

## Options for Aniket

| Option | Calls | Wall | Cost to the design |
|---|---|---|---|
| A. Raise the cap, keep the design (60 turns) | about 12,300 | about 1.3 h at 6x concurrency, 7.9 h sequential | None to the design. Needs approval of about 12k Opus calls and a fix for finding 2 first |
| B. 20 turns per run | about 4,100 | about 2.6 h sequential, about 0.5 h at 6x | About 12 positive and 4 negative oracle turns pooled per repeat; the delta will be noisy and may void on its own |
| C. Stub every role except the semantic appraisal call (about 1 call per turn) | about 3,000 | about 2.5 h sequential | Changes the system under test (no reply text, no trait review, no compression); then the baseline is no longer "the current arm" |
| D. Drop to 3 repeats | about 7,400 | 4.7 h sequential | Breaks D-048 (5 repeats) |

Recommendation: A, with finding 2 fixed first (set `NODE_EXTRA_CA_CERTS` for the CLI, or add an explicit, counted retry in the harness wrapper; I did not add a retry because the instruction was no silent retries and a counted retry is a design choice for you). Then run the 50 runs at concurrency 4 to 6.

## Reproduce

From `backend/` of this worktree (python: `/Users/aniketsaha/Projects/PALabs/AI_friend/.venv/bin/python`):

```
python -m evals.brainbench.baseline.slice4_labels 60t
python -m evals.brainbench.baseline.slice4_baseline run --arms current --seeds 1000 --repeats 1 --max-turns 10 \
    --raw /tmp/slice4-baseline/smoke/raw --progress /tmp/slice4-baseline/smoke/progress.log
# full baseline, once approved:
python -m evals.brainbench.baseline.slice4_baseline run --arms current,shuffled --repeats 5 --turns 60 --concurrency 4
python -m evals.brainbench.baseline.slice4_baseline summarize --raw /tmp/slice4-baseline/raw --out docs/brain-v4/results/slice-04/baseline
tail -f /tmp/slice4-baseline/progress.log
```

`summarize` has not been exercised on a full data set (only on none); it is unit-untested. It will be checked on the first real run.

## Not verified

- Whether the CLI tolerates 4 to 6 concurrent runs without more transport failures.
- The per-call dollar cost; the CLI's JSON reports it but the client does not surface it.
- That `system2_completed` reflects the semantic appraisal landing (see finding 2).
- D-050: the text of that decision is not in this worktree's `DECISION_LOG.md` (it ends at D-049); I took the pass rule from `prereg/slice-04.md` and your task message.
