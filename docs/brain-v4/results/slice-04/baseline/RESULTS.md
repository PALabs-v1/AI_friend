# Slice 4 baseline: not measurable at this tier

Run 2026-12-01 to 2026-12-03 with `gpt-6-luna`. Scored 2026-12-03. Design and pass rule: [`prereg/slice-04.md`](../../../prereg/slice-04.md), [`prereg/slice-04-seeds.md`](../../../prereg/slice-04-seeds.md). How it was run: [`HARNESS.md`](HARNESS.md).

**These are `gpt-6-luna` results. That model failed the match check against Opus twice** (D-090, [`slice-04-codex-match.md`](../../../prereg/slice-04-codex-match.md)).

## Verdict

**The pre-registered verdict is "not measurable at this tier"** (`void_not_measurable_at_this_tier`). Repeating the same input five times moved the headline number by more than the rule allows: 0.28 for `current` and 0.30 for `shuffled`, against a limit of 0.165. This is neither a pass nor a fail. The winner arm (flag on) was not run.

## What was measured

Whether mood goes up more on turns where the user's words are positive than on turns where they are negative. The number is Cliff's delta, from -1 to 1, between the two groups of per-turn mood changes (`user_valence_reaches_mood`). `current` is today's `main` with the slice 4 flag off. `shuffled` is the same, with the user's texts shuffled across turns, so it should sit near zero.

Each repeat pools five personas of 60 turns: 35 turns labelled positive and 11 labelled negative.

| Repeat | `current` | `shuffled` |
|---|---|---|
| 0 | 0.294 | -0.003 |
| 1 | 0.366 | -0.039 |
| 2 | 0.413 | -0.158 |
| 3 | 0.403 | 0.122 |
| 4 | 0.133 | -0.174 |
| **Mean** | **0.322** | **-0.050** |
| **Noise band** (largest minus smallest) | **0.281** | **0.296** |

The gap between the means is 0.372. Mean mood change per turn was 0.027 on positive turns and -0.006 on negative turns in `current`, and 0.006 and 0.019 in `shuffled`.

Leaving out turns with a call that failed every attempt changes nothing: there were none.

### What the numbers hint at, without showing it

All five `current` repeats are above all five `shuffled` repeats. The closest pair is 0.010 apart (0.133 against 0.122). This comparison was not pre-registered, was looked at after the run, and is not a significance test. It is a reason to measure better, not a result.

### Per persona

| Seed | Positive, negative turns | `current` mean (band) | `shuffled` mean (band) |
|---|---|---|---|
| 1000 | 7, 3 | 0.52 (0.48) | -0.20 (0.95) |
| 1001 | 1, 1 | 1.00 (0.00) | 0.20 (2.00) |
| 1002 | 4, 2 | -0.50 (0.50) | -0.30 (0.50) |
| 1003 | 10, 1 | 0.32 (0.80) | 1.00 (0.00) |
| 1004 | 13, 4 | 0.43 (0.42) | -0.28 (0.38) |

No single persona carries enough labelled turns to be read alone.

## Two problems with the design itself

1. **Too few labelled turns for this much model variation.** Only 11 negative turns stand behind each repeat. Running more repeats cannot help, because a largest-minus-smallest band can only grow. As a rough estimate, if the variance fell in proportion to the number of labelled turns, about 3.2 times as many would be needed to bring the band under 0.165. At this run's rate that is about 43,000 calls for `current` and `shuffled`. Neither assumption has been tested.
2. **The pass rule does not compare the flag with today's code.** It asks the flag-on arm to beat its own shuffled control by 0.33 and by twice the noise band. `current`, with the flag off, already has a gap of 0.37, which is over the first bar and under the second (0.59). The claim in the preregistration, that the user's words do not move mood, was measured on the path with no model. With the model's appraisal on, these numbers suggest the words may already move it. A flag-on run could pass without showing the flag did anything.

A smaller point: the shuffle is drawn once per persona, so where a persona has one negative turn, the one text that lands there decides its `shuffled` value (seed 1003 reads 1.00 in every repeat).

**So do not run the winner comparison under the current rule.** On these bands it would very likely be void as well. That is an inference from the baseline arms, not a measurement of the winner arms.

## What the recorded data also shows

Added later on 2026-12-03, from the same files. Details and the proposed new test are in [`prereg/slice-04-redesign.md`](../../../prereg/slice-04-redesign.md).

- On these runs a turn's mood change is `new mood = 0.752 × old mood + 0.2 × reading`, where the reading is the model's score of the message alone.
- The prompt asks whether the message is friendly or hostile. Of 3,000 readings, 2,902 were above zero and 2 below. In `current`, mood rose in all 5 repeats on "I'm heartbroken; I missed the deadline" and on "I'm sad about this; I failed my driving test".
- The old noise band left out which messages were asked. Counting that, one arm's score on 35 positive and 11 negative turns is uncertain by about ±0.42, so the 3.2 times estimate above is too optimistic about what more repeats of this design would settle.

## Health of the data

| Check | Value |
|---|---|
| Runs | 50 of 50 `ok`, 60 turns each, 0 invalid, 0 invalid reruns |
| Identical across all 50 | settings fingerprint `27e2c20123c7df4f`, code tree `a5dd49c4f723-a6120a50ca6d-487190d47af1`, `codex-cli 0.167.1`, model requested `gpt-6-luna`, stand-in embedder, all four slice flags off |
| Oracle labels | identical across arms and repeats |
| Calls in the 50 scored runs | 13,512 attempts, 1 failed and retried, 25 background calls cancelled |
| Calls in stopped runs | 801 further attempts, 14,313 in all |
| Lost-connection notices | 1,275 attempts (8.9% of all) |

The summary counts 7 retries and 10 failed attempts including archived runs. That undercounts: a stopped run keeps only its attempt count, so failures such as the 21 of 76 on the morning of 2026-12-03 are not in it.

### Where it ran, and why it stopped

| Session | Machine | Runs finished | Typical call (median of run medians) | Repeats |
|---|---|---|---|---|
| 2026-12-01 | Linux, Python 3.12.3 | 12 | 6.2 s | 0, part of 1 |
| 2026-12-02 | Mac, Python 3.13.18 | 24 | 8.1 s | rest of 1, 2, part of 3 |
| 2026-12-03 | Linux, Python 3.12.3 | 14 | 7.0 s | rest of 3, 4 |

Both arms are balanced on each machine, so the machine does not favour either arm. Repeats are not balanced, so each noise band includes any difference between machines or days. Codex reports no model name, so it cannot be shown that the same model served all three sessions.

The run stopped and resumed several times: a miscounted failure, timeouts, two pauses, the two moves and a slow network (D-091 to D-097). Unfinished runs were discarded and run again from turn 1. Those stops were decided on call failures, timing or the owner's request; no mood change or score was read while deciding.

## Differences from the preregistration

- The model is `gpt-6-luna`, not `claude-opus-5-5` (recorded before any full-run call, D-090).
- The run used two machines, not one (D-094, D-097).
- `current` is today's `main` with the flags off, not `a40f9edc` (D-079).
- Embeddings are a hashed-word stand-in, and there is no graph database (D-078, [limits](HARNESS.md#what-a-result-can-and-cannot-claim)).

## Not done, not verified

- The winner arms and the clamp control (preregistration item 3) were not run.
- No claim about other models, a local tier, a real embedder or a configured install.
- The harness fixes have had no independent review.
- The cause of the Codex connection errors, of the slow network on 2026-12-03 and of the one backend test hang in CI is not known.
- Slice 5's model-backed rule waits for slice 4's noise figures. Whether these `gpt-6-luna` figures serve is not decided.

## Files and how to check

- [`baseline_summary.json`](baseline_summary.json): the output of `summarize`, run from the frozen code at `bef1d38a`. No model calls.
- [`baseline_per_run.csv`](baseline_per_run.csv): one row per run, with its machine, calls and times.
- Raw run files stay out of Git, because they store the prompt of every failed attempt. They are in the research archive as `brain-v4-slice4-full-luna-complete-2026-12-03`, with `verify.py`.
- `verify.py` recomputes every pooled and per-persona number from the run files without importing the harness. It agreed with the summary on all of them, and its attempt counts matched the three sessions' job logs.
