# Slice 4 seed list and baseline protocol

Written 2026-10-30, before any slice 4 model call. Companion to `prereg/slice-04.md` (pass rule, D-050) and `DECISION_LOG.md` D-046, D-048. Nothing in this file was chosen after seeing a model output. The only data looked at before writing it were the lifesim oracle labels (counts of positive and negative `user_valence` turns), to confirm both classes exist.

## Seeds

Five persona seeds from the lifesim `dev` split (1000 to 1099; no held-out seeds), paired by position with the first five archetypes of `evals.lifesim.personas.PANEL`. The rule was fixed first (the first five dev seeds, the first five panel archetypes); no seed was swapped after inspection.

| Persona seed | Archetype | Turns | Positive-oracle turns | Negative-oracle turns |
|---|---|---|---|---|
| 1000 | steady_professional | 60 | 7 | 3 |
| 1001 | chatty_student | 60 | 1 | 1 |
| 1002 | forgetful_retiree | 60 | 4 | 2 |
| 1003 | volatile_creative | 60 | 10 | 1 |
| 1004 | terse_engineer | 60 | 13 | 4 |

Pooled: 35 positive, 11 negative. Seed 1001 has one turn in each class, so its per-seed delta is only 1 or -1 or 0 and is reported but carries no weight on its own. Counts come from `python -m evals.brainbench.baseline.slice4_labels 60t` (oracle only, no model). Oracle labels are the ones the suite defines: `Annotation.user_valence`, positive above 0.1 and negative below -0.1 (`user_valence_reaches_mood`, threshold 0.1). No label was added or changed.

## How turns are drawn

`evals.lifesim.generate.build(seed, archetype, "60t")`: the first 60 turns of the simulation, in lifesim order, with the turn timestamps the simulation assigns. Each run starts a fresh `CognitiveService` (throwaway SQLite files, default mood, no persona file, embedding endpoint pointed at a closed local port, as `baseline/defects.py::_LiveRig` does) and replays the 60 turns one `process_event` at a time under a `ManualClock`, through `evals.brainbench.affect_suite.run_affect_suite`. The headline is `user_valence_reaches_mood`: Cliff's delta between the per-turn mood (valence) change on positive-oracle turns and on negative-oracle turns, positive meaning positive turns move mood up more.

The pooled headline concatenates the per-turn outcomes of all five seeds within one repeat, then takes the delta. Per-seed deltas are reported beside it.

## Arms

| Arm | Config | Text fed to the brain |
|---|---|---|
| current | `AFFECT_USER_INPUT_ENABLED=False` (default) | the lifesim turn text in order |
| shuffled | `AFFECT_USER_INPUT_ENABLED=False` | the same turn texts permuted across the 60 turn slots; timestamps, turn ids and oracle labels stay in their original slots |

Shuffle rule: `random.Random(20261030 + persona_seed).shuffle(indices)` over `range(60)`; slot `i` receives the text of turn `indices[i]`. The shuffle depends only on the persona seed, not on the repeat, so repeat-to-repeat spread is model noise and not a different permutation. The winner arm (flag on) is not run in this baseline.

## Repeats and noise band (D-048)

5 repeats per arm per seed (repeat index 0 to 4), same turns, fresh service each time. Noise band for an arm = the largest pairwise difference of the headline delta across its 5 repeats (max minus min). Reported pooled and per seed. Void condition (`prereg/slice-04.md` item 2): a band above 0.165 on the pooled headline of either arm makes the pass rule void, "not measurable at this tier".

## Model and sampling

Only path: `backend/app/llm/claude_code_client.py` (local `claude` CLI, `--print`, no tools, neutral working directory). Model: the best model the CLI serves on this Mac, requested by full id `claude-opus-5-5`; the id the CLI reports is recorded in each run file from a `--output-format json` provenance probe. Every pipeline role is pinned to that one model by the harness wrapper (the pipeline passes Ollama model names the CLI rejects; see `results/slice-04/baseline/README.md`, finding 1). Temperature: the client and the CLI expose no temperature setting (`options_override` is ignored by `ClaudeCodeClient`, and `claude --help` has no temperature flag), so D-048's "lowest temperature the client allows" resolves to "the CLI default; not settable". Sampling noise is therefore the model's default, and the repeats measure exactly that. `--effort` is left at the CLI default for the same reason (no existing client path sets it). System 2 timeout is raised from the suite default 30 s to 120 s (the client's own timeout) so a slow frontier call is not recorded as a missing appraisal; this is the same value for both arms.

## Failure accounting

No silent retries. Every model call is logged with role, kind (`generate` or `generate_stream`), duration, outcome and prompt size. A call whose output is the client's error sentinel ("Error generating response." or "I'm having trouble thinking right now...") counts as failed. A turn with at least one failed call is flagged; headline numbers are computed over all turns (the suite's own definition) and a second set excluding flagged turns is shown beside them. A run that raises is recorded as failed and not retried.

## Budget gate

Projected calls = arms (2) x seeds (5) x repeats (5) x calls per run. If the projection exceeds 600 model calls or 3 hours of wall time, the full run does not start and the projection plus options are reported.

---

## Addendum, 2026-12-01 (before any full-run model call)

The text above is kept as written. Where this addendum differs, this addendum applies. The only model calls made before it are the 2026-10-30 smoke tests and replays in [`results/slice-04/baseline/README.md`](../results/slice-04/baseline/README.md). Seeds, turns, arms, shuffle rule, repeats, noise band, model and pass rule are unchanged.

| Topic | Now | Authority |
|---|---|---|
| Settings | Code defaults; `.env` is ignored; all four slice flags off except the arm's | D-077 |
| `current` arm | Today's `main` with the slice flags off, not `a40f9edc` | D-079 |
| Embeddings | A fixed stand-in (hashed words) replaces the closed port, which lost whole runs. Retrieval is not that of a real embedder | D-078 |
| Winner arms | `winner` and `winner_shuffled` set `AFFECT_USER_INPUT_ENABLED` | `prereg/slice-04.md` arms |
| Failed calls | At most 2 retries (after 2 s and 5 s), every attempt recorded. This replaces "No silent retries ... not retried" | D-055 |
| Invalid run | The semantic appraisal never applied a reading on some turn, including a reply that could not be read. Not scored | D-055; the unreadable-reply case is D-080 |
| Failed or aborted run | Stops the job. It runs again from turn 1 on resume and the old file is kept | D-054; D-080 |
| Second headline | Excludes turns with a call that failed every attempt (a recovered call does not exclude its turn) | D-080 |
| System 2 timeout | Long enough for all three attempts of one call (397 s at the 120 s client timeout), the same for every arm | D-080 |
| Isolation | One process per run; the run process makes no network connection | D-080 |
| Budget gate | Superseded: the full design is approved. Stop at the first usage-limit message | D-054 |

How to run it: [`results/slice-04/baseline/HARNESS.md`](../results/slice-04/baseline/HARNESS.md).

## Second addendum, 2026-12-01 (before any full-run model call): the model

Authority: D-090. Where this differs from the text above, this applies. Seeds, turns, arms, shuffle rule, repeats, noise band, void condition and pass rule are unchanged.

| Topic | Now |
|---|---|
| Model | `gpt-6-luna`, in place of `claude-opus-5-5`, for the baseline and the later winner comparison |
| Path | The harness's Codex client: Codex CLI 0.167.1, signed in through ChatGPT, no tools. Codex reports no model name, so the run files record the model requested |
| Calls with no app system prompt | Codex's own default instructions (D-087), reasoning effort `medium` |
| Where | The Linux machine of D-084, 4 runs at once |

**Seen before this was written:** per-turn mood changes of `current` on the first 37 turns of seeds 1000 and 1001, twice on Opus and twice on `gpt-6-luna`, for the model screen ([`slice-04-codex-match.md`](slice-04-codex-match.md)). Those turns are part of this design; the runs are not part of the data set. The headline measure was not computed on any of them. `gpt-6-luna` failed the screen both times and agreed with itself less than Opus did, so these results are about `gpt-6-luna` only, and its noise band may be wider.
