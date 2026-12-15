# Slice 8, step 1: current-facts block (flag off, model-free)

Written for Aniket. Status: built behind `MEMORY_TEMPORAL_TRUTH_ENABLED` (default off). Gate tests pass. **No model call was made and nothing is measured.** The flag does nothing useful until beliefs exist, and beliefs need the slice 7 extractor, which is not built. Plan source: `phases/04-slice-plan.md` slice 8 and D-023; there is no slice 8 preregistration yet. Design chosen 2026-12-15 (D-112).

## The problem

Retrieved memory snippets (`memory_store.search_memories`, used at `surfacing_agent.py:262` and `action.py:773`) carry no link to beliefs. A stale snippet ("I live in Bergen") can surface after the belief store says Oslo, and nothing tells the model which is current.

## What this step does

| Piece | Where |
|---|---|
| Read the user's facts at an explicit time, never the store's default current query (which ignores validity time and would show a future-dated update early) | `backend/app/cognitive/temporal_read.py`, `read_facts` |
| Tell a present question from a past one in code; resolve "last month", "N units ago", "in 2020" with the slice 7 time resolver; "used to", "before I", "back in" with no date get the whole timeline | `classify_temporal_intent` |
| Show an unresolved (DISPUTED) slot as unresolved, never as one value | `_unresolved_lines` |
| Show other people's facts only when the message names them; the user's own always | `_relevant` |
| Label (not drop) a retrieved snippet that names a replaced value and no current value for that slot | `mark_stale` |
| Put the block after the shared history, next to the question; text goes through the same injection gate and wrapper as memories | `ActionService._build_current_facts` |
| Store unreadable: the block says current facts are unavailable and snippets are not labelled | `HEADING_UNAVAILABLE` |
| Flag off: prompt byte-identical, store never touched (tested) | `Config.MEMORY_TEMPORAL_TRUTH_ENABLED` |
| The `+temporal` BrainBench arm now has its flag and is runnable | `backend/evals/brainbench/switchboard.py` |
| 28 gate tests, no model | `backend/tests/test_temporal_read.py` |

History is never removed: a past question gets the rows that held then, or the timeline with corrected mistakes labelled. The slice 7 note that a future-dated update takes effect early applies only to the store's own default query; this read does not use it.

## Limits

- **Labelling is a text match, not a link.** A snippet is labelled when it names a replaced value as a whole word and names no current value for that slot, and the value is at least 3 characters. "Bergen" in an unrelated snippet gets a caveat it does not need. A snippet that names the fact without the value ("my old city") is missed. Linking snippets to beliefs by source turn needs memories to record the turn at write time; that is the second design choice and is not built.
- **Year phrases resolve to 1 January.** "In 2020" asks for the state on 2020-01-01.
- **"In June" style phrases are not resolved**; the question is treated as present. Only the phrases listed in `resolve_time_expression` are.
- **Multi-valued facts** (`likes`, `hobby`) are all listed; there is no cap per predicate beyond 20 lines in all.
- **No relevance ranking.** Every current fact about the user is listed (up to 20), not only the one asked about.
- **One full read of the belief table per chat turn** (`query_historical_beliefs`), filtered in Python. Fine for the thousands of rows a year of use produces; a per-subject query is the fix if it ever shows in the latency numbers.
- The rest-phase replay (`subconscious_agent.py:847-899`) works on `memory_store`, not the belief store, so it cannot delete belief rows; no code path in this step writes to the belief store.

## Not measured, and what would measure it

The slice plan's measure needs beliefs, the paired current and historical questions, the `obsolete_win` metric and three arms (temporal block, full-history bare model, V3). None of that can run until the extractor exists and Aniket approves a model run (D-065 floors, 20-turn timing first). This step is the read half that run will test.

## Restart

Nothing changes for a running system: the flag is off. To try it later: set `MEMORY_TEMPORAL_TRUTH_ENABLED=true` and restart the backend; it only has effect once beliefs exist.
