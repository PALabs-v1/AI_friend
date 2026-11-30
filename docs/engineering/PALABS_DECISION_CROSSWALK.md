# PALabs decision and history crosswalk

Snapshot for reconciliation, 2026-11-30. This is a navigation aid, not a new
decision log or proof that a behavior works. The [V4 decision log](../brain-v4/DECISION_LOG.md)
contains the questions, decisions and later corrections; the [project state](../brain-v4/PROJECT_STATE.md)
records work and its evidence. Check the current code and revision before using
historical implementation claims. [Workspace map](WORKSPACE_MAP.md) explains
repository and archive boundaries; [resume checkpoint](PALABS_RESUME_CHECKPOINT.md)
records the current review gate.

Status below means **active** for a standing direction, **historical** for a
recorded outcome or snapshot, **superseded** for a premise corrected later,
and **unresolved** for a named decision or evidence gap. An active decision is
not evidence that its planned mechanism has been implemented or evaluated.

| Topic | Status and practical meaning | Source |
|---|---|---|
| Goal and framing | Active: architecture first, with reactive, deliberative and reflective layers; fiction supplies design questions, not evidence. Human-realism claims require measures. | D-009, D-014, D-015 in [decision log](../brain-v4/DECISION_LOG.md) |
| V3 work | Active freeze; historical outcome: retain work and records, with W1 full model-backed run and W3 review incomplete at the recorded checkpoint. PR and CI status in that entry are dated, not live. Unfreezing or merging #218 is the owner's decision. | D-010; [V3 coverage](../brain-research-v3/work/COVERAGE.md); [project state](../brain-v4/PROJECT_STATE.md) |
| Repository split and archive | Active: product, benchmark, research, private partnership and website checkouts are separate. D-037 says copy now and cut over after V3 is unfrozen; root `brain-v4/` stays an archive until the owner directs removal. V4's live ledger stays in AI_friend until cutover. | D-011, D-037; [workspace map](WORKSPACE_MAP.md) |
| Privacy and sharing | Active: partnership material is private. Partner-media privacy is unresolved until integration (D-008). Conversation transcripts and their detailed index are local historical evidence; do not move private contents into tracked records. | D-008, D-037; `partnerships/README.md` (local sibling) |
| Direct work on main | Active for Aniket's sessions: commit to main and fetch/rebase before direct push; preserve the safety restrictions in the owner override. The owner reaffirmed direct push and a stop for review for this reconciliation on 2026-11-29. | D-016, D-073; [CLAUDE.md](../../CLAUDE.md); [resume checkpoint](PALABS_RESUME_CHECKPOINT.md) |
| GPU | Active: no home-GPU work until Aniket hands it back and approves the specific use. The machine's old capacity and service state are historical, not a current availability check. | D-013, D-036; [project state](../brain-v4/PROJECT_STATE.md) |
| Model access and identity | Active: today’s models are test vehicles; the longer-term from-scratch model is a research goal, not a demonstrated easier path. A model is chosen per mind at creation; backup/restore uses the same model and one live copy. Offline test copies may be used under D-029. Current owner direction: no third-party API key is needed for now; this does not decide removal of the optional provider. | D-026, D-027, D-029, D-032 to D-035, D-073; [resume checkpoint](PALABS_RESUME_CHECKPOINT.md) |
| Honesty and authored background | Active design: answer sincerely about being AI in character; authored human backstory is labeled background, not lived memory. Runtime/eval completion needs its own evidence. | D-004, D-018, D-019; [slice 9 preregistration](../brain-v4/prereg/slice-09.md) |
| Causal and comparison gates | Active: a component counts as closed when a predeclared intervention changes the claimed behavior measure; compare improvement with V3 and a bare model using the same persona and history. | D-020, D-021; [slice plan](../brain-v4/phases/04-slice-plan.md) |
| Repo-intel | Historical: the original prompt's phases 0–6 were reported done and phase 7 was subsequently started on owner direction. Current file coverage and stale-analysis state must be obtained from the local tool at the current revision; neither parsing nor a historical coverage count proves understanding or runtime behavior. | `prompt.md` (local sibling, phases and gates); [roadmap reconciliation](repo-intel/ROADMAP_RECONCILIATION.md); [usage](repo-intel/USAGE.md) |
| Slice plan approval | Active: D-041 approved slices 0–15, with slice 2 split into 2a/2b. Later D-046 and D-050 to D-051 select order and pass rules; D-064 to D-067 approve further preregistration numbers. Recorded builds and current evidence are in project state and per-slice results. | D-041, D-046, D-050, D-051, D-064 to D-067; [project state](../brain-v4/PROJECT_STATE.md) |
| Mood premise | Superseded: the earlier claim that mood did not feed sampling was corrected in D-056. D-057 selects the verified gaps for slice 4b; D-068 overrides the D-064 proactive-valence-key line, and D-069/D-070 specify the placebo and quality guard. | D-052, D-056 to D-058, D-064, D-068 to D-070; [4b results](../brain-v4/results/slice-04b/README.md) |
| Temporal-memory wiring | Unresolved reconciliation: D-042 says wire the store inside slices 4 and 5, while the slice plan assigns the writer and read-time supersession to 7 and 8. Determine from current code and subsequent decisions whether D-042 was fulfilled or needs a recorded correction; do not infer it from either document alone. | D-023, D-042; [slice plan](../brain-v4/phases/04-slice-plan.md), [slice 7 preregistration](../brain-v4/prereg/slice-07.md) |
| Baseline and evaluation | Historical/unresolved: D-054/D-055 set the slice 4 run design and counted retry policy, but the full baseline was paused before any full-run call. Resume requires owner go after the reset. Slice 4b's model measure remains unrun in the last recorded result. Slice 5's model-backed rule awaits the slice 4 noise estimate. | D-048, D-050, D-051, D-054, D-055; [project state](../brain-v4/PROJECT_STATE.md) |
| Critic debt | Unresolved: slice 5 round 2 failed and its fixes were not re-reviewed; 4b and 10a also used two rounds and their last fixes were not re-reviewed. The final-project critic is separately recorded; do not silently treat it as a third per-unit round. Slice 10a requires a fresh held-out set because the post-fix set was contaminated. | D-071, D-072; [slice 5](../brain-v4/results/slice-05/README.md), [slice 10a](../brain-v4/results/slice-10a/README.md) |
| Slice 9 raters | Unresolved: the numeric rules were approved, but rater 2 and the adjudicator still need naming before the rating run. | D-066; [slice 9 preregistration](../brain-v4/prereg/slice-09.md) |
| Reconciliation and resume | Awaiting owner review: the current checkpoint and resume plan are ready to review. No model-backed run or GPU operation follows solely from the reconciliation request. | [resume checkpoint](PALABS_RESUME_CHECKPOINT.md); `prompt.md` phase 7 (local sibling) |

## Conversation scope and limits

The prior reconciliation inventoried two top-level Claude sessions and 47
nested subagent logs in the local Claude project directory. The earlier session
covers the V3 work, architecture-first shift and V4 slices; the later session
concerns Graphify access and coverage. Resumed context and subagent handbacks
can repeat earlier messages. This table points to durable project records
rather than treating transcript repetition as a new owner decision. Raw logs
remain local; they were not copied here. The Git status, external services,
remote CI and GPU state cited in older records were not refreshed for this
crosswalk.
