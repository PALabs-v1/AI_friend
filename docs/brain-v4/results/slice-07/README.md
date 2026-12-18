# Slice 7: belief writer, extractor and eval built (flag off, no model run)

Written for Aniket. Status: the deterministic half of the writer is built behind `BELIEF_WRITER_ENABLED` (default off). Gate tests pass. **The only model calls so far are the 20-turn timing runs; no floor is measured.** The extractor and the eval harness are now built too (below) and the backend builds the extractor when `BELIEF_WRITER_ENABLED` is on (default off, so no extra model call by default). Plan: [`prereg/slice-07.md`](../../prereg/slice-07.md) (floors approved, D-065). Scope chosen 2026-12-15: the approved plan, model-free, source turn in the `provenance` string (D-111).

## What exists

| Piece | Where |
|---|---|
| Writer: schema and evidence-span checks, subject and predicate normalization, derived confidence, record ids, the conflict table, the failure record | `backend/app/cognitive/belief_writer.py` |
| Frozen predicate list with cardinality and the lifesim attribute each one is scored against | `backend/app/cognitive/belief_predicates.json` |
| Time phrases resolved in code (today, yesterday, last/next week/month/year, "N units ago", "in N units", "in March 2024", "since 2020") | `resolve_time_expression` |
| Failure log, created on first use so a database that never ran the writer is byte-identical | `TemporalMemoryStore.log_belief_extraction` |
| Pipeline hook: a background task after stage 10, finalized `USER_MESSAGE` turns only, not awaited | `CognitivePipeline._schedule_belief_write` |
| BrainBench arm `+belief-writer` (a V4 arm; `all` skips it) | `backend/evals/brainbench/switchboard.py` |
| 91 gate tests, no model | `backend/tests/test_belief_writer.py` |

## Where this build chose, and the plan did not

These were open items in the plan. Each is pinned by a test; Aniket can reverse any of them.

1. **A `past` statement is not written** (`skipped_past`). The store has no closed-row insert and a past fact must not become the active value. Plan revision 2 allowed this fallback.
2. **An update that starts before the active belief is not written** (`skipped_out_of_order`) instead of raising `InvalidIntervalError`.
3. **A hedged value over a plain one is a CONFLICT, not an UPDATE.** The plan's gate-test list says "hedged-over-plain stays UPDATE", but its own confidence mapping (0.9 plain, 0.6 hedged) makes that impossible: `classify_contradiction` needs the new confidence to be at least the old one. The test pins the real behavior. The lifesim gold has no hedged claims, so no score covers it.
4. **`hobby` is multi-valued** (append-only), as the plan says, although the lifesim treats hobby as a replaceable slot. Rule 5 (current value on updated slots) cannot be met for hobby slots; that is a gap in the plan, not a bug.
5. **A `future` update takes effect at once** in the store's default current query, which ignores validity time. The slice 8 read (D-112) uses an explicit time and does not show it early.
6. **Third-party facts are stored** with `subject_kind=third_party` in provenance (D-059). There is no user-delete or export-exclusion code yet; the marker is what that code will read.

## Extractor and eval (D-113, built model-free)

| Piece | Where |
|---|---|
| LLM extractor: variant A (one `INTERPRETATION` call) and B (plus one `EVALUATION` verification call that names the supported candidates; unread verifier reply keeps nothing). Prompt describes the schema in prose with no example answer (D-105), fences the turn as data. Transport errors map to `timeout` / `llm_error`. | `backend/app/cognitive/belief_extractor.py` |
| Gold loader, counter, oracle replay | `backend/evals/belief_gold.py` |
| Harness: seeded sampling, frozen matching rules, metrics, cluster bootstrap, precision audit, controls, run record | `backend/evals/belief_eval.py` |
| Backend wiring: `CognitiveService` builds `LLMBeliefExtractor` over the shared LLM service only when the flag is on; settings `BELIEF_EXTRACTOR_VARIANT` (default `A`) and `BELIEF_EXTRACTOR_MODEL` (empty: the service default) | `backend/app/cognitive/core.py`, `backend/app/config.py` |
| Gate tests, fake models only (23 + 10 + 35) | `tests/test_belief_extractor.py`, `test_belief_gold.py`, `test_belief_eval.py` |

Reproduce (no model): `cd backend && python -m evals.belief_gold counts --split validation --horizon 1y --count 12`, then `python -m evals.belief_eval plan|controls --split tune --horizon 6m --count 12`.

**The plan's panel counts reproduce once three claim kinds are added.** Validation seeds 3000-3011, 1y: 30,334 turns, 396 user self claims, 12 correction turns, 12 untruthful, 0 hedged all match. The writer's gold has 1,054 claim turns, 1,243 slot records, 415 unique assertions and 107 supersession pairs. The plan's 1,279, 444 and 118 appear only when person status, person relation and belief stance (36 records, 29 assertions, 11 pairs) are added; the frozen predicate list cannot represent them. Floors are scored on the 415 / 107 denominators, and the sampled panel leaves those 36 turns out of both the claim and the noise group.

**Controls on tune 6m, 12 personas (no model):**

| Arm | Recall | Failure rate | Update-slot current value | Shuffled recall | History violations |
|---|---|---|---|---|---|
| Oracle (perfect extractor) | 1.000 | 0.000 | 47 of 47 | 0.036 | 0 |
| Oracle with 30% of records dropped, 10% of values wrong | 0.813 (lower 0.766) | 0.000 | 0.787 (lower 0.707) | 0.032 | 0 |

Oracle replay on validation 1y: 81 of 81 update slots end on the gold value, 0 history violations. One slot is excluded and counted as `unstated_final` (seed 3003, user music: the final true value is never said by the user, so no extractor could recover it).

Call projection (tune 6m, 12 personas): 1,509 calls for A, at most 3,018 for B. Validation 1y: 3,162 for A, at most 6,324 for B. Worst case for the plan (both arms on tune, the winner on validation as B) is 4,527 + 6,324 = 10,851, under the 14,400 ceiling.

**Choices this build made (reversible, tested):**

1. Current value on an updated slot means the gold value is the **only** current value. A store that keeps the replaced value current beside the new one fails (caught by a mutation test).
2. Recall counts assertions, not records: an assertion is recalled if any statement of it is matched. Restatements are common, which is why even the oracle with 30% drops keeps 0.81.
3. Value matching: equal after casefold and punctuation strip, or a whole-word run of the other. Frozen before any model run.
4. Hobby slots stay append-only (point 4 above). The oracle replay shows the cost: 2 of the 12 correction turns (both hobby) end as `written`, not `corrected`.
5. The shuffled control compares each turn with another sampled turn's records. The oracle scores 0.036 on it, so the scorer measures text, not ids.
6. The harness CLI has `plan` and `controls` only. No command reaches a real model.

## 20-turn timing on a Colab L4 (2026-12-18, D-114)

Variant A, tune split, 20 seeded turns per model, at `ed0e4246`, Ollama on an L4 (23 GB). **Nothing was scored against gold.** The reading of the replies below is mine, not a metric.

| | `qwen2.5:3b` | `qwen2.5:14b` |
|---|---|---|
| Replies in the requested shape | 3 of 20 | 20 of 20 |
| Failure reason | 17 `not_object` (a bare list, not `{"beliefs": [...]}`) | none |
| Seconds per call after the first | 0.86 | 2.44 |
| First call, with model load | 108.1 | 7.1 |
| Variant A on tune (1,509 calls) | 0.36 h, about 1.0 unit | 1.02 h, about 2.8 units |
| Worst-case plan (10,851 calls) | about 7 units | about 20 units |

- **`qwen2.5:3b` is not usable with this prompt.** Besides the shape, it invents facts: "Hello there." became `hobby = reading`.
- **`qwen2.5:14b` turns single events into lasting preferences.** "I had pad thai for dinner" became `favorite_food`, "I need a cup of tea" became `usual_drink`, and a joke about quitting became a future job title. By my reading 8 of its 15 records are supported by the turn and 7 are wrong or junk. That would miss the 0.85 precision floor, so the prompt needs work on the tune split before the tournament.
- The call budget is not a constraint: the ceiling is 14,400 and the whole plan fits in about 20 units for the larger model.
- Fixed after the run: the time projection included the model load (first call) in the per-call cost, and precision counted predicates outside the frozen list (now reported as `out_of_vocabulary_records`, as prereg rule 4 counts in-vocabulary records only).

Raw replies are in the research data archive, folder `brain-v4-slice7-timing-colab-l4-2026-12-18`. The session was stopped afterwards (0.78 units used in the day, including two idle sessions stopped first).

## Prompt check on a 200-turn sample (2026-12-18, D-114)

`qwen2.5:14b`, variant A, on a Colab L4 at `1c013c3a`. 200 seeded turns (66 with a slot claim, 134 without) from tune seeds 2100-2111, outside the tournament panel (2000-2011). Same turns for both prompts. v2 adds one paragraph: an event that happened once gives no item, and favorite, usual, routine and hobby predicates need the message to say so. **A sample this size decides no floor.**

| | v1 (in the repo) | v2 (not adopted) |
|---|---|---|
| Assertion recall (cluster 95%) | 0.83 (0.73 to 0.94) | 0.85 (0.78 to 0.93) |
| Failed calls | 0 | 0 |
| Claim turns: records matching a label | 69 of 75 | 69 of 73 |
| No-claim turns that produced a record | 45 of 134 | 48 of 134 |
| Label-matched share, design weighted | 0.10 | 0.10 |
| Shuffled recall | 0.04 | 0.04 |

- **The rule did not help.** Recall and the over-extraction rate are unchanged within noise, so v1 stays.
- **The problem is turns that state nothing.** On turns that do state a fact, the model is mostly right (69 of 75). It also writes a record for one in three turns that state none: a meal eaten becomes a favorite, small talk becomes `likes`, an errand becomes a hobby. Each sampled no-claim turn stands for about 13, so these dominate precision.
- **Precision is far under its 0.85 floor, by a hand reading and not the blind audit.** Even if every unmatched `likes`, `knows` and claim-turn record in v1 were true (the first two have no gold), design-weighted precision would be about 0.30. Reaching 0.85 needs about 42 of the 50 records on no-claim turns to be true, and most are meals, errands or small talk.
- Raw replies, the v2 prompt file and the job script are in the research data archive, folder `brain-v4-slice7-prompt-sample-colab-l4-2026-12-18`.

## What is not built

- The A/B tournament and the floors. The harness now has `score` (a seeded subsample, guarded). Prompt wording alone did not fix over-extraction (above); the verification pass (variant B) or a different gate is next.
- The precision audit rating (100 records for Aniket, 30 for a second rater). The harness writes the rater file and combines labels; no one has rated.
- Slice 8 beyond step 1 (D-112 built the read-side block): joining assertion ids to snippets before ranking, cache invalidation.
- Anything in #231 beyond the approved plan: bitemporal `valid_at` and `known_at`, `person_id` audience slots. Those wait for #233, #235 and #252.

## Restart

Nothing changes for a running system: the flag is off. To try it: set `BELIEF_WRITER_ENABLED=true` (optionally `BELIEF_EXTRACTOR_VARIANT` and `BELIEF_EXTRACTOR_MODEL`), then restart the backend. Each finalized user turn then costs one extra model call (two for variant B), in the background. Do not turn it on before the timing run and the floors are measured.
