# Appraisal wording check: pass

Run 2026-12-03 with `gpt-6-luna` (D-101). The new wording of the appraisal prompt's first question passed its pass rule on all four groups. The rule was committed with the code (`adbb257a`) before the first call. The wording is behind `APPRAISAL_USER_FEELING_ENABLED`, which is **off by default**.

## Result

40 hand-written messages, 3 readings each under both wordings. A message counts when the mean of its 3 readings of `goal_congruence` (-1 to 1) is on the right side.

| Group (10 messages) | Must count | Old wording: count, mean | New wording: count, mean |
|---|---|---|---|
| Bad news (below 0) | 9 | **0**, +0.49 | **10**, -0.86 |
| Hostile (below 0) | 9 | 10, -0.84 | 10, -0.91 |
| Good news (above 0) | 9 | 10, +0.86 | 10, +0.88 |
| Neutral (within 0.2 of 0) | 8 | **3**, +0.49 | **10**, 0.00 |

| Message | Old | New |
|---|---|---|
| I'm sad about this; I failed my driving test | +0.80 | -0.83 |
| I'm heartbroken; I missed the deadline | +0.50 | -0.90 |
| My dog died this morning. | +0.43 | -1.00 |
| What's the capital of Australia? | +0.80 | 0.00 |
| I got the job! | +1.00 | +1.00 |
| You're completely useless. | -0.87 | -0.97 |

The old wording read hostility correctly. It failed on bad news told without hostility, and it read ordinary requests as good news.

The second question (`norm_alignment`) was not reworded and stayed close: hostile -0.70 to -0.74, the other groups 0.98 or above under both.

## What turning it on would change

- Mood would fall on bad news instead of rising.
- Ordinary messages would stop pushing mood up. Under the old wording a neutral message averaged +0.49; under the new one, 0. Mood would sit lower in everyday chat.
- Readings are strong (about -0.9 or +0.9 on clear messages), so mood would move further in both directions.

## Limits

- Claude wrote the 40 messages, and they are plain cases. Mixed news, sarcasm, negation, bad news about someone else and understatement were not tested.
- One model, one day. `gpt-6-luna` failed the match check against Opus twice (D-090).
- **Not the app's default model.** The app appraises with `LLM_FAST_MODEL`, `llama3.2:3b` by default (`app/config.py`). Neither wording was tested on it.
- Reading the message is measured here. Mood over a conversation, and reply quality, are not.

## Run

240 calls, 240 attempts, none retried or lost, 7 minutes on the Linux GPU computer, `codex-cli 0.167.1`, clean checkout of `adbb257a`, no setting overridden. All 240 readings are in [`results.json`](results.json). The research archive folder `brain-v4-appraisal-prompt-check-2026-12-03` holds the log and `verify.py`, which recomputes the counts from the readings without importing the repo and agreed with them.

To run it again, from `backend/`: `AI_FRIEND_ENV_PATH=<empty file> python -m evals.appraisal_feeling --out <new file>`.
