# Preregistration draft: slice 4, second design

**Status: PROPOSED; the three open choices are made (D-100), the plan as a whole is not yet approved.** Written for Aniket, 2026-12-03, after the [baseline](../results/slice-04/baseline/RESULTS.md) came out not measurable. Nothing here replaces [`slice-04.md`](slice-04.md) until Aniket approves it. The baseline keeps its verdict under the old rule.

**Not looked at:** what the flag-on build scores on any message, and which messages its word list reacts to. Both stay unseen until this plan is approved and committed.

## What the baseline data showed

1. **A turn's mood change is fixed arithmetic plus one number from the model.** On a text-only turn with code defaults, `new mood = 0.752 × old mood + 0.2 × reading`. Solving all 3,000 recorded turns backwards gives a two-decimal reading every time (largest error 4e-16).
2. **The reading depends on the message alone.** The prompt holds only the message (`appraise_semantic_drift`). The same message in the two arms got mean readings that correlate at 0.965. So a reading can be recorded once and replayed.
3. **Most of the uncertainty was never in the old rule.** The old noise band measured the model repeating itself. It did not count which messages happened to be asked. With 35 positive and 11 negative turns, the 95% range of one arm's score is about ±0.42.
4. **The model almost never reads a message as negative.** Of 3,000 readings, 2,902 were above zero and 2 below (lowest -0.2). "I'm heartbroken; I missed the deadline" averaged +0.76. "I'm sad about this; I failed my driving test" averaged +0.78. The prompt asks whether a message is friendly or hostile, not how the user feels. In the flag-off runs mood **rose in all 5 repeats** on both of those messages, and rose on 42% of negative-labelled turns (58% of neutral, 75% of positive).
5. **Some labels cannot be read from the words.** "I met with Fatima about the office move" is labelled negative, as is "it was pouring rain".

## Claim under test

With `AFFECT_USER_INPUT_ENABLED` on, mood follows the user's valence better than with it off, given the same model readings.

## Method

| Step | What | Model calls |
|---|---|---|
| 1. Messages | Dev seeds 1005 to 1099, each paired with panel archetype `PANEL[(seed - 1000) % 12]`, first 60 turns. Seeds 1000 to 1004 are left out because their flag-off results have been seen | none |
| 2. Readings | The product's own appraisal prompt, once for each distinct message, `gpt-6-luna` through the harness's Codex client, recorded with the message | about 3,400, plus retries |
| 3. Replay | The real pipeline code with a stand-in client that returns the recorded reading: flag off and flag on, each with the text in order and shuffled | none |

At 4 calls at once and the baseline's typical 6 to 8 seconds a call, step 2 takes roughly 1.5 to 2 hours. The old design needed about 13,500 calls for each pair of arms.

**Validity gate, before any score.** Replaying the baseline's own recovered readings through the same code, flag off, must reproduce all 3,000 recorded mood changes to within 1e-9. If it does not, stop: the replay is not the product.

## Measures

**Primary:** `D` = Cliff's delta with the flag on, minus Cliff's delta with the flag off, on the same turns and readings. Cliff's delta is the baseline's measure (`user_valence_reaches_mood`, labels beyond 0.1), pooled over all seeds. Its 95% interval comes from resampling whole persona seeds, 10,000 times.

**Pass:** the interval's lower end is above 0 **and** `D` is at least **L**. `L` is **0.147** (Aniket, D-100), the "small effect" cutoff the first preregistration already named. It was defined for a single Cliff's delta, so using it for a difference is a convention, not a derivation.

**Also required:** with the flag on, the score on in-order text beats the score on shuffled text, lower end of the interval above 0.

**Also required to pass (D-100), because an ordering score can pass while mood still rises on bad news:** with the flag on, mood must rise on a smaller share of negative-labelled turns than with the flag off. Without this, "heartbroken" could still lift mood as long as good news lifted it more. A mean change below zero would be too weak a check: flag off already averages -0.006 there.

**Reported, not part of the pass:** both arms' own scores; the share of negative-labelled turns where mood falls; the same measures on labels beyond 0.3 (chosen after reading the 11 negative messages of seeds 1000 to 1004).

## How precise to expect this to be

Estimated from the baseline data with a placebo flag that ignores the text, by resampling turns:

| Persona seeds | Positive, negative turns | 95% range of `D`, plus or minus |
|---|---|---|
| 5 | 35, 11 | 0.33 |
| 20 | 166, 35 | 0.16 |
| 40 | 314, 72 | 0.13 |
| 100 | 807, 172 | 0.08 |

Read these as optimistic: resampling turns ignores that turns of one persona go together, and the real flag may vary more than the placebo. At ±0.08, a true effect equal to `L` passes about half the time, and one well above it nearly always.

Sharing readings between the arms is what makes this work: the model's own noise in the difference fell from about 0.10 to 0.12 with separate readings to 0.03 to 0.05 with shared ones.

## What this can and cannot show

- Only the text-only path with code defaults: appraisal weight learning off, no voice or camera input, no idle time decay.
- One model's readings (`gpt-6-luna`, which failed the Opus match check twice), synthetic messages, a stand-in embedder.
- It measures mood, not whether replies get better.
- If the appraisal prompt changes, the recorded readings are void and step 2 runs again.

## Decided (D-100)

1. **The appraisal prompt is fixed first,** as its own change with its own test. Finding 4 means mood can rise on plainly bad news today. Whether the flag would cancel that is not known and has not been looked at.
2. **`L` = 0.147.**
3. **The direction check is part of the pass.**

Because the prompt will change, the figures above describe the old prompt's readings. The precision estimate has to be read as a guide, and the validity gate uses the old prompt's recorded readings, which test the replay code and not the new prompt. This plan is put to Aniket again once the prompt change is in, before any call in step 2.

## Reproduce the figures

`replay_noise.py` in the research archive folder `brain-v4-slice4-full-luna-complete-2026-12-03`, run from `backend/` with the raw folder as its argument. Its output is `replay_noise.out` beside it. No model calls.
