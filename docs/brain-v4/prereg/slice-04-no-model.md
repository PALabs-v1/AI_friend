# Preregistration: slice 4 without a model

**Status: RUN, passed (2026-12-03); [result](../results/slice-04/no-model/RESULTS.md).** Approved by Aniket (D-103) and committed before any run code. Written for Aniket after D-102. It replaces the 3,400-call draft ([`slice-04-redesign.md`](slice-04-redesign.md)).

**Not looked at:** what the flag-on build scores on any of these messages, and which of them its word list reacts to. Both stay unseen until this plan is approved and committed.

## Claim under test

When no model appraisal runs, turning `AFFECT_USER_INPUT_ENABLED` on makes mood move in the direction of the user's words.

"No model appraisal" means the second, slower appraisal is off, fails or is cancelled by the next message. The word list then is the only way a text-only message reaches mood.

## How a turn moves mood here

With code defaults, `new mood = 0.7 × old mood + 0.24 × v`, where `v` is the word list's score of the message (0.21 in place of 0.24 when trust is below 0.3). With the flag off, mood from a start of 0 stays 0 on every turn ([slice 2a](../results/slice-02a/README.md)), so the flag-off score is 0 by construction.

## Method

| | |
|---|---|
| Messages | Dev seeds 1005 to 1099, archetype `PANEL[(seed - 1000) % 12]`, first 60 turns: 772 positive and 161 negative turns (labels beyond 0.1) |
| Code | The real pipeline, model appraisal off, code defaults, stand-in embedder, start mood 0 |
| Arms | Flag off and flag on; flag on also with the texts shuffled across turns |
| Model calls | None. Runs on the Mac |

**Validity gate, before any score:** with the flag off, every mood change is exactly 0, and the flag-on changes match the formula above to within 1e-9. If not, stop.

## Pass rules

All three:

1. **Direction of mood:** Cliff's delta of mood change, positive against negative turns, flag on. It must be at least 0.147, and the lower end of its 95% interval above 0. Intervals resample whole persona seeds, 10,000 times.
2. **It follows the words:** that score in order beats the score on shuffled text, lower end of the difference above 0.
3. **Bad news:** among negative-labelled messages, the share the word list scores below 0 must exceed the share it scores above 0, lower end of the difference above 0.

### Fixed before running

- An interval is the 2.5th to 97.5th percentile of 10,000 resamples of the 95 seeds, drawn with `random.Random(20261203)`. All arms use the same resampled seeds.
- Shuffling moves texts only, once per seed, with `random.Random(20261030 + seed)` as in the baseline. Labels and times stay in place.
- Rule 3 counts turns, not distinct messages.
- Scores are computed on all labelled turns; no turn is dropped.
- A failed gate or a crash means no verdict, never a fail.

**Rule 3 replaces the check of D-100,** which asked mood to rise on fewer negative turns than with the flag off. Here the flag-off mood never moves, so it never rises, and nothing could beat it. Counting falls of mood instead would not work either: mood fading after earlier good news is a fall too, whatever the message says. So rule 3 reads the word list's score of the message itself.

## Reported, not part of the pass

- The share of positive and of negative messages the word list scores at all. A pass can come from reading a small share.
- The same word list on the 40 plain messages of the [appraisal check](../results/slice-04/appraisal-prompt/RESULTS.md), which were written on 2026-12-03, after the list.
- Change in `trust_benevolence` and `trust_competence` by label. The flag moves these too, and no slice 4 measure covers them.
- Rules 1 to 3 with the 18 turns left out whose text names the feeling from the label ("I'm heartbroken; ..."). These are 18 of 933 labelled turns.

## What a pass would not show

- **Nothing about installs where the model appraisal runs.** The flag is one global switch and also changes those: the share of old mood kept per turn goes from 0.752 to 0.56. A pass here supports turning it on only where there is no model appraisal.
- 0.147 is an easy bar against a flag-off score of exactly 0. It shows the direction is right, not that mood is read well.
- English, text only, simulated messages built from templates.
- Whether replies get better.
