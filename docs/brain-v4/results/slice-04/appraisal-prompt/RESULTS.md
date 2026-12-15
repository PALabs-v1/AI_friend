# Appraisal wording check: pass on `gpt-6-luna`, fail on both local models

Run 2026-12-03 with `gpt-6-luna` (D-101). The new wording of the appraisal prompt's first question passed its pass rule on all four groups. The rule was committed with the code (`adbb257a`) before the first call. The wording is behind `APPRAISAL_USER_FEELING_ENABLED`, which is **off by default**.

**The same check later failed on both local models the app can appraise with** (D-105). See [Local models](#local-models). The two sections after this one are about `gpt-6-luna` only.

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
- **Not the app's default model.** The app appraises with `LLM_FAST_MODEL`, `llama3.2:3b` by default (`app/config.py`). It was tested afterwards and [failed](#local-models).
- Reading the message is measured here. Mood over a conversation, and reply quality, are not.

## Run

240 calls, 240 attempts, none retried or lost, 7 minutes on the Linux GPU computer, `codex-cli 0.167.1`, clean checkout of `adbb257a`, no setting overridden. All 240 readings are in [`results.json`](results.json). The research archive folder `brain-v4-appraisal-prompt-check-2026-12-03` holds the log and `verify.py`, which recomputes the counts from the readings without importing the repo and agreed with them.

To run it again, from `backend/`: `AI_FRIEND_ENV_PATH=<empty file> python -m evals.appraisal_feeling --out <new file>`.

## Local models

Run 2026-12-03 on the same 40 messages with the same pass rule, through the app's own `OllamaClient` (D-105). `llama3.2:3b` is the code default for `LLM_FAST_MODEL`. `qwen2.5:3b` is what Aniket's checkout is set to.

**Both fail.** Cells are: messages that count, mean `goal_congruence`.

| Group | Must count | `llama3.2:3b` old | `llama3.2:3b` new | `qwen2.5:3b` old | `qwen2.5:3b` new |
|---|---|---|---|---|---|
| Bad news (below 0) | 9 | 8, -0.38 | 7, -0.27 | 0, 0.00 | 0, 0.00 |
| Hostile (below 0) | 9 | 10, -0.73 | **3**, -0.13 | 0, 0.00 | 0, 0.00 |
| Good news (above 0) | 9 | 3, +0.04 | 8, +0.29 | 0, 0.00 | 0, 0.00 |
| Neutral (within 0.2 of 0) | 8 | 3, +0.33 | 10, 0.00 | 10, 0.00 | 10, 0.00 |

### Why: the model returns the prompt's example

The prompt ends with an example answer: `goal_congruence` 0.0, `norm_alignment` 1.0, `expectedness` 0.5. Readings equal to it in all three numbers, out of 120 for each wording:

| Model | Old wording | New wording |
|---|---|---|
| `qwen2.5:3b` | 120 | 120 |
| `llama3.2:3b` | 59 | 92 |
| `gpt-6-luna` | 8 | 12 |

- `qwen2.5:3b` gave the example for every message, insults and bereavement included. Its neutral "pass" is the same copy.
- On `llama3.2:3b` the new wording made copying more common. Hostile messages came back as the example 26 times in 30, against 8 under the old wording. That, more than a changed judgement, is the drop from 10 to 3.
- On neutral messages the example is also a correct answer, so copying and judging cannot be told apart there.

The raw replies were not saved in these runs, so 20 more calls were made to see them: five messages, both wordings, both models ([`raw-replies.json`](raw-replies.json)). In all 20 the whole reply was one JSON object with the three keys and nothing before or after it, so the app read the replies correctly. 18 were the example exactly (`qwen2.5:3b` 10 of 10, `llama3.2:3b` 8 of 10). The other two were `llama3.2:3b` changing one or two of the numbers. The check now saves each raw reply and counts copies.

### What this means for the app

On these 40 messages, with `qwen2.5:3b` and either wording, the model appraisal reports every message as neutral and perfectly polite. A reading of 0 pulls mood toward 0 on each text turn (`new = 0.752 × old + 0.2 × reading`), so the words do not move it. Nothing here was measured over a conversation, on another model, or with another prompt.

Do not turn `APPRAISAL_USER_FEELING_ENABLED` on with `llama3.2:3b`: it reads hostility worse than the old wording.

### Run

240 calls for each model, none retried or lost, under 2 minutes each, on the Linux GPU computer with the model fully on the GPU. Ollama 0.33.2, `/api/chat`, the app's options (temperature 0.7, `top_p` 0.9, `num_predict` 128, `num_ctx` 8192), clean checkout of `31a1cca2`, empty env file. Readings, model digests and request options: [`results-llama3.2-3b.json`](results-llama3.2-3b.json), [`results-qwen2.5-3b.json`](results-qwen2.5-3b.json). The research archive folder `brain-v4-appraisal-local-check-2026-12-03` holds the log, `verify.py` (recomputes the counts without importing the repo; it agreed) and `echo.py` (the copy counts).

To run it again, from `backend/`: `AI_FRIEND_ENV_PATH=<empty file> python -m evals.appraisal_feeling --provider ollama --model qwen2.5:3b --out <new file>`.

### Candidate without the example (D-106): not completed

A second check, the app's prompt beside a candidate that has no example answer, was started on 2026-12-03 on both local models (480 calls). Its output files were not copied off the GPU computer before that machine went offline, so there is no result here. D-106 was retired on 2026-12-15 because D-107 replaces the prompt route with a typed encoder (#230). The app's prompt was not changed. The check is still in the code as `--plan no-example`.
