# PALabs reconciliation checkpoint

Status: **in progress**, 2026-11-29. This is a working checkpoint, not an
approval to resume implementation or a claim that workspace reconciliation is
complete. The product checkout began at `5db22edc5e652b6ed0413237931914ea05dc5912`.

## Owner direction

Aniket asked to reconcile the workspace, stop for his review before resuming
planned work, and commit and push changes directly to main. Third-party API keys
are not needed for now. This does not decide the future fate of the existing
optional Anthropic provider. Home GPU remains subject to D-013 and D-036; V3
remains frozen by D-010. Preserve existing worktrees and local data.

## Conversation evidence

The local Claude project directory contains two main JSONL transcripts and 47
nested subagent transcripts, spanning 2026-09-24 to 2026-11-04. The raw records
and detailed indexes remain local. Historical summaries are leads to check
against source and revision, not runtime verification. The September cycle
built and measured portions of V3; the full W1 model-backed memory run and W3
trust tournament were not completed at the recorded stop. On October 28 the
focus moved to architecture and repo intelligence. D-041 approved the V4 slice
plan; work then continued through 4b and 10a. The November session concerned
Graphify coverage.

## Evidence and current gates

- V4 status: `docs/brain-v4/PROJECT_STATE.md` and `DECISION_LOG.md` provide the
  log and decisions. The status header and slice-plan label now reflect D-041 and later entries;
  the slice matrix remains a recorded-state summary, pending full reconciliation.
- The slice 4 baseline is recorded as not run. Slice 4b's model measure was not
  run and its last fixes were not re-reviewed after two critic rounds. Slice 5's second critic failed, fixes were made, and no third review was
  performed. Slice 10a's final fixes were not re-reviewed and its held-out set
  was contaminated; a fresh held-out evaluation is needed. Respect the two-round
  per-unit critic cap and distinguish any end-of-project review from a new
  per-unit round.
- The approved slice 4 baseline design and retry conditions are D-050, D-054
  and D-055. The recorded pause requires the owner to say go before resumption.
- The earlier repo-intel snapshot #93 at `5db22edc5e65` reports 963/993 read,
  961 reviewed and zero independently verified. This is AI_friend scope, not
  all PALabs. Coverage counts nine files with stale analysis stages: seven have
  stale read/review hashes and two have stale reviewed hashes. Its open claim
  count is reading-batch terminology, not necessarily an evidence claim. Refresh
  this checkpoint after the current review and inventory.
- `AI_friend-research-data/MANIFEST.tsv` listed 178 entries, all checked against
  local size and SHA-256 on 2026-11-29. Fifty other files were outside that
  manifest (48 under `codex-drafts`, plus the index and README). The check did
  not validate those extras against an independent expected inventory.

## Resume gate

Finish the workspace map, coverage reconciliation, source and decision
crosswalk, archive inventory, documentation links and independent review. Record
remaining uncertainties with paths and evidence. Present the checkpoint to
Aniket and stop for review. Do not start model-backed runs or use home GPU on
this checkpoint's authority.
