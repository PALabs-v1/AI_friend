# Slice 7: belief writer, deterministic core (flag off, no extractor yet)

Written for Aniket. Status: the deterministic half of the writer is built behind `BELIEF_WRITER_ENABLED` (default off). Gate tests pass. **No model call has been made and nothing is measured.** The extractor, the one step that needs a model, is not built, so with the flag on the writer logs once and writes nothing. Plan: [`prereg/slice-07.md`](../../prereg/slice-07.md) (floors approved, D-065). Scope chosen 2026-12-15: the approved plan, model-free, source turn in the `provenance` string (D-111).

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

## What is not built

- The extractor (prompt plus `ModelRole.INTERPRETATION` call) and its eval. Needs a model run, so it needs Aniket's go-ahead and the 20-turn timing first (stop if the projection exceeds 14,400 calls, D-065).
- The verification pass (variant B), the gold-replay control, the shuffled control and the lifesim counter. The plan's panel counts (1,279 slot records, 444 unique assertions, 118 pairs, 12 corrections) are still unreproduced; no floor is frozen on them until they are.
- Slice 8 beyond step 1 (D-112 built the read-side block): joining assertion ids to snippets before ranking, cache invalidation.
- Anything in #231 beyond the approved plan: bitemporal `valid_at` and `known_at`, `person_id` audience slots. Those wait for #233, #235 and #252.

## Restart

Nothing changes for a running system: the flag is off. To try it later: set `BELIEF_WRITER_ENABLED=true` and configure an extractor (none ships), then restart the backend.
