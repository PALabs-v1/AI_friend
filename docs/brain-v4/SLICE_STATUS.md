# Brain V4 slice status and resume gates

Snapshot: 2026-11-30. Runtime and slice evidence below was checked against
product `main` at `0585018d` before this reconciliation document was added;
the changes in this reconciliation do not alter the Brain V4 runtime.
This matrix reconstructs the recorded state from the approved [slice plan](phases/04-slice-plan.md),
[decision log](DECISION_LOG.md), [project-state log](PROJECT_STATE.md) and
committed source and results. It is a documentation review, not a fresh test,
model run, production check or independent verification of every code path.
“Recorded” means a prior log or result reports it; “source present” means the
file or configuration was checked in this checkout. A missing result document
is not proof that no work occurred in another worktree or session.

The original plan has 16 numbered parents (0–15), with 2 split into 2a and 2b.
D-057 and D-062 added 4b and 10a. Flags below are **code defaults**, not the
current values of a running installation. Preregistration decisions made after
a document was written supersede its retained proposal wording.

| Slice and intended outcome | Recorded state and evidence | Next gate / uncertainty |
|---|---|---|
| **0 — Claude Code LLM client** | Wave A records it built and pushed (`966d5514`), with later corrections from a live call. [`claude_code_client.py`](../../backend/app/llm/claude_code_client.py) is present. [Project log](PROJECT_STATE.md#progress-log) | Review the current client and cancellation debt before a model run; no new smoke call was made in this review. Model-backed work awaits the owner's go. |
| **1 — state ledger and offline interventions** | Wave A records `e4d46172`; [`ledger.py`](../../backend/app/state/ledger.py) and [`interventions.py`](../../backend/app/state/interventions.py) exist. Later log records 3 of 12 unbound rows bound and 9 left unbound with reasons. | Before relying on an intervention, inspect the current row, binding, and offline-copy guard; nine unbound rows remain a documented limitation, not nine completed causal tests. |
| **2a — instrument and no-model baselines** | [Results](results/slice-02a/README.md) record a real-service `architecture_only` rig and matching digests across three local collections; [`bare_model.py`](../../backend/evals/brainbench/bare_model.py) is present. Findings are scoped to System 1, text-only, null-model conditions. | Use the recorded harness and frozen inputs when establishing comparable baselines; do not generalize these traces to sensory or model-backed behavior. No collection was rerun here. |
| **2b — per-tier V3, bare-model and current-brain baselines** | Planned after 2a; D-048 sets the noise-band rule. No completed per-tier V4 results were found in the committed `results/slice-*` folders reviewed. | Establish each named tier and noise band; GPU availability limits the local 4B–9B tier. Absence of a result folder is not proof no untracked pilot exists. |
| **3 — 135M–7B size sweep** | Plan and D-035 describe a held-out controllability study; no completion is recorded in the reviewed project log. | GPU hand-back under D-013/D-036, data and provider-terms decisions, and preregistered outcome precede a run. A null trend is a valid result. |
| **4 — user-input affect** | [Result](results/slice-04/README.md) and source show `AFFECT_USER_INPUT_ENABLED` defaults false. The current-message lexical variant won the recorded tournament. The final project log records the model-backed baseline as not run. | The margin is approved by D-050, contrary to the old proposal label in the result's opening paragraph. Reconcile the uncommitted baseline harness before use and obtain the owner's go after the pause; then run the approved baseline and comparison before claiming an effect. |
| **4b — mood reply-length style** | [Result](results/slice-04b/README.md) and D-071 record the chosen style variant behind `MOOD_STYLE_DRIVE_ENABLED`, default false. The model-backed measure is a harness, not a run. Both critic rounds failed; last fixes shipped without re-review. | Separate review of final fixes from fresh evaluation and the two-round cap. D-068–D-070 override portions of D-064; D-069's repeat-split placebo makes a future pass conditional on that correction. |
| **5 — trust integrity from conduct evidence** | [Result](results/slice-05/README.md) records matched-input deterministic traces and two critic rounds; round 2 failed and fixes were not re-reviewed. Source default for `TRUST_EVIDENCE_MODEL_ENABLED` is false. | D-051 approved rules 2–5 and 7; model-backed rule 6 has no numeric bar until slice 4 supplies frontier noise. The trust suite was not run. The result's opening “proposed” wording predates D-051. |
| **6 — remove dead live wiring** | Wave A records `6f036aec` and says the live injection was dropped while modules remain for reproducibility (D-040). | Recheck the actual live paths and relevant tests before relying on the old no-consumer conclusion; V3 remains frozen. No runtime trace was rerun here. |
| **7 — temporal belief writer** | [Preregistration](prereg/slice-07.md) exists; D-059 specifies third-party handling and D-065 approves floors. No completed slice-7 result was found in the reviewed results directory. | Check for existing implementations before building. D-065 calls for timing 20 turns first and stopping for a decision if projected calls exceed 14,400; preserve deletion and export rules in D-059. |
| **8 — supersession at read** | Planned after 7 by [slice plan](phases/04-slice-plan.md#slice-8-enforce-supersession-at-read-m); no completion is recorded in the reviewed V4 progress log. | Trace actual current and historical retrieval paths and dependency on 7; compare with both V3 and the full-history bare-model arm under D-021. |
| **9 — AI self-knowledge and labeled background** | [Preregistration](prereg/slice-09.md) exists. D-060/D-061 set the check and game scope; D-066 approves numbers and two raters. Existing self-knowledge files do not alone establish this slice is complete. | Name rater 2 and adjudicator before the rating run (D-066); verify existing functionality and build/evaluate against the approved preregistration. |
| **10 — persona-write threshold sweep** | [Preregistration](prereg/slice-10.md) and D-067 approve the grid and rules. No completed sweep was found in the reviewed V4 results directory. | Slice 10a precedes the sweep (D-062/D-067). D-063 calls the frontier Stage B provisional until rechecked on the local tier; owner review and model-run gate remain. |
| **10a — persona value screen** | Source default for `PERSONA_VALUE_SCREEN_ENABLED` is false. [Results](results/slice-10a/README.md) and D-072 record two failed critic rounds and final fixes without re-review. The post-fix 40/40 held-out score is contaminated by tuning on three held-out misses. | Fresh held-out data is needed for a generalization estimate. Review final fixes subject to the two-round cap; do not present the contaminated 40/40 as independent evidence. The lexical screen's documented language and paraphrase limits remain. |
| **11 — corroborated slow-state writer** | Planned after 10, with bounded temperament drift disabled until evidence supports it (D-025/D-038). No completed slice-11 result is recorded in the reviewed progress log. | Obtain sweep-derived N and bands first; verify immutable-core and offline-copy rules before implementing or enabling. |
| **12 — inner-life candidate test** | Planned after 8; D-028 governs the candidate/ablation decision. No completed slice-12 result is recorded in the reviewed progress log. | Preregister outcome, effect size and deadline before enabling; evaluate against ablation and placebo. Dreams must not become facts. |
| **13 — model-role routing** | [Results](results/slice-13/README.md) record implementation and a cold critic pass with fixes. It records 15 calls rather than the plan's 16 because one was a comment. | Scope is `backend/app` outside clients: scripts, evals, `main.py` and embeddings are excluded, and capability negotiation is not enforced. No fresh routing test was run here. |
| **14 — embedding provenance** | Wave A records `4d42db5a`; a later project-log entry records a seven-check Postgres/pgvector script on a throwaway container. | This is historical local database evidence, not a current deployment check. Apply `backend/db/schema.sql` before deploying that schema; validate current database and migration conditions first. |
| **15 — conformance measure and stub backend** | Planned after 0, 2a and 13; no completed slice-15 result is recorded in the reviewed progress log. | Check existing backend/interface work before implementing. The planned round-trip and unsupported-capability checks must pass before claiming conformance. |

## Updates after the 2026-11-30 snapshot

On 2026-12-01 Aniket approved resuming the roadmap (D-075). Model-backed runs
and GPU work still need a separate go-ahead. The slice rows above are the
2026-11-30 snapshot. Also on 2026-12-01 the slice 4 baseline harness was
copied to `main` and reviewed. The same day, D-077 to D-079 were resolved as
recommended and the harness was fixed and checked offline. No real model has
run it; the smoke test is approved to start on Aniket's word (D-082), and the
full run needs its own go-ahead. D-080 is resolved. home-gpu is free for that
run (D-083); its setup is open (D-084). See [how to run it](results/slice-04/baseline/HARNESS.md) and the
[review](results/slice-04/baseline/REVIEW.md). This updates the
uncommitted-harness note below.

**2026-12-03, slice 4:** the model-backed baseline ran on `gpt-6-luna`, 50 of 50
runs. The pre-registered verdict is "not measurable at this tier": the noise
bands (0.28 and 0.30) are above the 0.165 limit. The winner comparison has not
run, and should not run under the current pass rule. See the
[result](results/slice-04/baseline/RESULTS.md). This updates the slice 4 row.
The appraisal prompt has a new wording behind `APPRAISAL_USER_FEELING_ENABLED`
(off), which [passed its model check](results/slice-04/appraisal-prompt/RESULTS.md).
The slice 4 flag is to be tested without a model (D-102); the
[plan](prereg/slice-04-no-model.md) is approved (D-103). It was run and
[passed](results/slice-04/no-model/RESULTS.md). Aniket chose to keep the flag
off and close slice 4 (D-104). The same wording check then
[failed on both local models](results/slice-04/appraisal-prompt/RESULTS.md#local-models)
(D-105): they mostly or always return the prompt's example answer. A follow-up
check with a prompt that has no example (D-106) was not completed and was
retired on 2026-12-15. D-107 replaces the generative appraisal prompt with a
typed encoder (#230), so the slice 4 flag stays off and the prompt route stops.

Slice 7 (D-111, 2026-12-15): the deterministic half of the belief writer is
built behind `BELIEF_WRITER_ENABLED` (off) with gate tests and no model call.
D-113 adds the LLM extractor (variants A and B), the gold counter and the eval
harness, all tested with fake models. Nothing wires the extractor into the
running system and no floor is measured; the first model call needs a go-ahead.
See [results/slice-07/README.md](results/slice-07/README.md).

Slice 8 (D-112, 2026-12-15): step 1 is built behind
`MEMORY_TEMPORAL_TRUTH_ENABLED` (off): a current-facts block read at an explicit
time, past-tense handling, and labels on stale snippets. No model call; it has
nothing to read until the slice 7 extractor exists. See
[results/slice-08/README.md](results/slice-08/README.md).

## Conflicts and preservation notes

- Resolved 2026-12-01 (D-076): temporal memory is wired in slices 7 and 8, not
  in 4 and 5 as D-042 said. D-042's wiring was never done: no call to the
  store's public methods was found in `backend/app` outside its own module at
  `590c653d` (code search, not a live-turn trace).
- The baseline harness and seed preregistration are recorded as uncommitted in
  `.claude/worktrees/agent-adab96b2975adf663`. On this review the worktree's
  status showed those baseline files as untracked. Preserve them; they are not
  evidence that the full baseline ran, nor are they automatically on `main`.
- The project log records that `/tmp` was wiped, including slice 5 critic
  evidence. Its committed result README remains a report of those findings,
  not a replacement for the lost original verdict.
- The plan's local-Claude/Ollama execution policy and home-GPU restrictions
  remain; Aniket has since said no third-party API key is needed for now and
  requested review before resuming the roadmap. No model or GPU run is
  authorized by the existence of this matrix.
