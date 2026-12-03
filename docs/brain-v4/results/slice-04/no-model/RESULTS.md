# Slice 4 without a model: pass, on a narrow claim

Run 2026-12-03 under [`prereg/slice-04-no-model.md`](../../../prereg/slice-04-no-model.md) (D-103). The plan was committed before the run code, and the run code (`c7111328`) before the run. No model calls.

**With no model appraisal, turning `AFFECT_USER_INPUT_ENABLED` on moves mood in the direction of the user's words. It does so while reading only about one in four positive or negative messages.** The flag is still off.

## Pass rules

95 simulated conversations of 60 turns: 772 positive and 161 negative turns.

| Rule | Result | 95% interval | Needed | |
|---|---|---|---|---|
| Direction of mood (Cliff's delta, flag on) | 0.440 | 0.351 to 0.525 | at least 0.147, lower end above 0 | pass |
| Follows the words (in order minus shuffled) | 0.474 | 0.377 to 0.567 | lower end above 0 | pass |
| Bad news (negative messages scored down minus up) | 0.248 | 0.179 to 0.321 | lower end above 0 | pass |

Flag off: mood never moved (score 0). Flag on with shuffled text: -0.034. Without the 18 turns whose message names the feeling, all three still pass (0.422, 0.461, 0.239).

## How much the word list reads

| Turns | Scored up | Scored down | Not scored |
|---|---|---|---|
| Positive (772) | 197 (25.5%) | 1 | 74.4% |
| Negative (161) | 3 | 43 (26.7%) | 71.4% |
| Neutral (4767) | 587 (12.3%) | 1 | 87.7% |

On the 40 plain messages of the [appraisal check](../appraisal-prompt/RESULTS.md), which did not decide the verdict:

| Group of 10 | Down | Not scored | Up |
|---|---|---|---|
| Bad news | 5 | 4 | 1 |
| Good news | 0 | 8 | 2 |
| Hostile | 7 | 3 | 0 |
| Neutral | 0 | 10 | 0 |

- "I'm heartbroken; I missed the deadline" scores 0.
- "I got the job!" scores 0.
- "My best friend is moving away and I don't know what I'll do." scores +0.60.

## Side effects of turning it on

- **Trust in goodwill (`trust_benevolence`) rises over a conversation.** It follows the word list's score, which reads many neutral messages as positive and almost none as negative. Over 60 turns it rose by 0.23 on average (median 0.21, largest 0.44), against 0 with the flag off. No slice 4 rule covers this.
- `trust_competence` ended the same either way. It climbs on every message in both arms, a defect already recorded in `docs/brain-research-v3/findings.md`.
- Mood fell on 90% of negative turns, mostly by fading from earlier good news. That is why the bad-news rule reads the score of the message and not the mood change.

## What this does not show

- **Nothing about installs where the model appraisal runs.** The flag is one switch and changes those too: the share of old mood kept per turn goes from 0.752 to 0.56.
- 0.147 is an easy bar against a flag-off score of exactly 0.
- English, text only, simulated messages built from templates; whether replies get better.

## Checks

The replay gate held on all 17,100 turns: flag off, no mood change; flag on, each change matched `0.7 × old + 0.24 × score` within 1e-9, with trust never low enough to change the factor. One connection to a local vector store was attempted and blocked. [`summary.json`](summary.json) has every figure. The research archive folder `brain-v4-slice4-nomodel-2026-12-03` holds `turns.csv` and `verify.py`, which recomputed the three point values and the counts without the repo's code and matched them; it did not recompute the intervals.

To run it again, from `backend/`: `AI_FRIEND_ENV_PATH=<empty file> python -m evals.brainbench.baseline.slice4_nomodel --out <new folder>`. About 3 minutes.
