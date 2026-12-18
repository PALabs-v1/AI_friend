# DECISION LOG: Brain V4

Records every point where the work needs Aniket's judgment. Nothing here is resolved silently. Each entry states the question, the alternatives, a recommendation, and the answer once given, quoted as chosen.

**Format:** `D-NNN` · status `OPEN | RESOLVED | SUPERSEDED` · resolve-by phase · blocking?

**Numbering.** D-001 to D-008 are the decisions Aniket took on 2026-09-27, earlier called D1 to D8. Their full text, options and consequences stay in `06-decisions.md`; this log holds the summary and the pointer so there is one place to look. D-009 onward are new.

---

## D-001 to D-008: the 2026-09-27 decisions (RESOLVED)

| ID | Was | Decision | Full text |
|---|---|---|---|
| D-001 | D1 | Perceived feeling is a pure goal, with no dependence bound. Participants in any study still consent, can stop, and are told it is an AI. | `06-decisions.md` |
| D-002 | D2 | Internal raters and a few people first. The 120-person external study is planned, run only if internal results justify it. | `06-decisions.md` |
| D-003 | D3 | The model stays pluggable per deployment. The realism eval compares local small, larger local and frontier tiers. | `06-decisions.md` |
| D-004 | D4 | Always disclose it is an AI when asked; never claim a human past or body. | `06-decisions.md` |
| D-005 | D5 | Persona authored once, by the user. Core fixed; the rest drifts slowly within human ranges. | `06-decisions.md` |
| D-006 | D6 | The brain owns turn-taking. A voice partner renders and recognizes only. | `06-decisions.md` |
| D-007 | D7 | Partnership is a capability (P, workstream V4-12). | `06-decisions.md` |
| D-008 | D8 | Privacy for partner media: decide at integration. Still open until a partner is chosen. | `06-decisions.md` |

---

## D-009: Focus of this cycle
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 00 · **Blocking:** no

**Question.** After a pause, what is the focus: carry on with V3 workstreams and long GPU runs, or work out the brain architecture itself?

**Alternatives.** (a) Architecture-first design cycle. (b) Finish V3 first, then redesign. (c) Both in parallel.

**Recommendation.** (a).

**Decision.** (a) "Architecture-first design cycle (Recommended)". In Aniket's words: shift "from training for longer hours to actually figure out the brain architecture, not just as a mimic of human mind", with the position unchanged that an AI cannot be conscious, and the aim being "a closed loop on how close can we create".

**Consequence.** Long benchmark and training runs stop being the default activity. Work is research, design, written records and small measured slices after approval. V3 stays as the base.

---

## D-010: What happens to the open V3 work
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 00 · **Blocking:** no

**Question.** PR #218 is open, two W3 trust builds are finished but uncommitted, and the W1 GPU run is owed. What now?

**Alternatives.** (a) Freeze and record. (b) Merge #218 now, defer W3 and W1. (c) Finish W3 only.

**Recommendation.** (a).

**Decision.** (a) "Freeze and record (Recommended)". Nothing is deleted.

**Consequence and how to resume V3.**
- PR #218 stays open at `c58ee1ae` (26/26 checks pass). Merge is Aniket's call.
- W3: both builds are intact, uncommitted, in worktrees `codex-w3a` and `codex-w3b` (branches `codex/brain-v3-w3a`, `-w3b`, base `5b5d11fd`). A read-only copy of each (patch plus untracked files) is in `AI_friend-research-data/codex-drafts/w3-builds-2026-10-28/`. Their reports, as read on 2026-09-29: W3-A flag-off, hostile trust 0.200, recovery +0.092 after 100 positive turns, 24 cells per arm with no errors. W3-B default-on, hostile trust 0.000, recovery +0.0125, 48 cells with no errors. Neither was reviewed by a critic. To resume: rebuild the blind critic setup (two repo copies with the builders' ADRs and result files removed, random X/Y labels), run critic round 1 (0 of 2 rounds used), integrate the winner flag-off by `git apply --3way`, since both builds are behind `c58ee1ae` in `decision.py` and `pipeline.py`.
- W1: run `baseline` against `+temporal` with `llm_augmented` on dev seeds 1000-1011, `3m` horizon, about 10 hours. Needs home-gpu and a working Ollama (D-013). The pilot and the stopped partial run are not usable results.
- Everything else queued in `docs/brain-research-v3/work/COVERAGE.md` stays queued: SW, W8, wave C (W6, W7, W11), W12, scale, chaos, integration.

---

## D-011: Where the documentation lives
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 00 · **Blocking:** no

**Question.** Where does a Glioma-style record (state file, decision log, phase files, risk register) live for V4?

**Alternatives.** (a) Move `brain-v4` into the repo, tracked. (b) Keep it untracked in `PALabs/brain-v4`. (c) A fresh folder in the repo, old one left alone.

**Recommendation.** (a).

**Decision.** (a) "Move brain-v4 into the repo, tracked (Recommended)".

**Consequence.** The folder is `docs/brain-v4/` on branch `Aniket-a14/brain-v4-design-10f9894b`. The old `~/Projects/PALabs/brain-v4/` stays as an archive until Aniket says to remove it. The earlier rule "untracked on purpose" in the README no longer holds; the README was updated. Raw `*.log` files from Codex runs are left out of the repo (one was 1 MB); the prompts and written reports are kept.

---

## D-012: Helpers for research and review
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 00 · **Blocking:** no

**Question.** Which tools may I use for independent research, review and code?

**Decision.** Codex, Antigravity (`agy`) and Claude sub-agents. Gemini CLI was not chosen. Aniket added: "also use codex for coding too".

**Consequence.**
- Codex does research and cold critique as before (briefs free of my conclusions, reports kept unedited), and may also write code in its own worktree once a slice is approved.
- Antigravity runs as a second independent researcher; I check how it runs here before the first brief.
- Codex and Antigravity send the brief text to their providers. Briefs carry design text only: no `.env`, no secrets, no user data.
- Standing rules still apply: max 2 critic rounds per unit, critics never see builder reasoning, no git writes in another agent's worktree, Codex launched detached.

---

## D-016: Work directly on `main`, no PRs
**Status:** RESOLVED (2026-10-28, Aniket, stated mid-session, not asked as a choice) · **Resolve by:** Phase 00 · **Blocking:** no

**Decision.** In Aniket's words: "i want you to work directky now on the repo, no prs nothing, add that in your claude.md too ... you can niw push code directky to main". Commit on `main` and push with `git push origin HEAD:main`; no feature branch, no PR.

**Consequence.**
- Root `CLAUDE.md` has a new section, "Owner override: work directly on main", that wins over "Branching" and "After every task" for Aniket's sessions. Contributors keep the PR flow. The old text is kept, not deleted.
- Guardrails kept: no secrets, no `--no-verify`, no force-push of any kind, no `reset --hard`, no `sudo`; rebase on `origin/main` and pass the hooks and covering tests before each push.
- This supersedes the branch `Aniket-a14/brain-v4-design-10f9894b` and draft PR #219. The same commits go to `main`; GitHub then shows #219 as merged.
- Not covered: PR #218 (`brain-v3`) is frozen by D-010. Pushing it to `main` is a separate decision for Aniket.

---

## D-017: Shared instructions for every agent
**Status:** RESOLVED (2026-10-28, Aniket, stated mid-session) · **Resolve by:** Phase 00 · **Blocking:** no

**Decision.** Aniket: "symlink means claude.md, gemini,md, agents.md those types so all of ai agents can work on same mindset"; the Glioma project is not part of this one, so it is not linked.

**Done and checked.** In the repo, `AGENTS.md` and `GEMINI.md` were already committed symlinks to `CLAUDE.md`. Added `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` symlinks in `~/Projects/PALabs/` pointing at `AI_friend/CLAUDE.md`, so a session started in the parent folder loads the same file. Verified with a one-line probe: Antigravity (`agy`) and Codex (`codex exec -m gpt-6-sol`) both quoted the new "Owner override" section; Claude loads it directly. The local checkout `~/Projects/PALabs/AI_friend` was fast-forwarded to `origin/main`.

---

## D-013: Use of home-gpu in this cycle
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 01 · **Blocking:** no

**Decision.** "Do not use it; ask each time (Recommended)". No work on home-gpu without Aniket's go-ahead for that specific use. I do not even probe it beyond a reachability check when asked.

**Question.** home-gpu now serves the Glioma capstone too, its storage and services changed, and Ollama is not running. Should this cycle use it?

**Alternatives.** (a) Do not use it until a slice needs it; ask first each time. (b) Set up a separate Ollama and data area for V4 on `/data`, sized for the shared disk (36 GB free). (c) Use only the Mac for now.

**Recommendation.** (a). The cycle is design-first, so nothing needs a GPU yet. Nothing on that machine is touched without Aniket's go-ahead, since the capstone has priority.

---

## D-014: What to take from Vision Quest (Jocasta)
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 01 · **Blocking:** no

**Decision.** Ideas (1) portable identity and memory and (2) continuity after a transfer. Idea (3), the inherited-drive failure case, was not chosen; DR-032 stays as the standing rule and is not a research topic here. No account of episodes 5 and 6 was given, so none is used. Both ideas go into the identity-and-continuity brief as fiction-inspired questions, labeled as such (R-07).

**Question.** What from the show should shape the design? I could not find a recap of episodes 5 and 6; the sources I found stop at episode 4 and say Jocasta holds the preserved consciousness of Dr. Josephine Carrington. Candidate ideas that fit this project: (1) identity and memory that can be separated from the model or body that runs them, so a mind can move between models (this is D-003 and D-005 pushed further); (2) what continuity means after a transfer, and what the system should say about itself; (3) the failure case, an inherited grudge or drive that overrides current judgment, which maps to our rule that no affect state overrides safety (DR-032).

**Recommendation.** Take ideas (1) to (3) as design questions for the research briefs, label them as fiction-inspired, and let Aniket add what the episodes showed. Do not treat the show as evidence about minds.

---

## D-015: How the closed loop is framed, and the Phase 01 plan
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 00 · **Blocking:** no

**Decision.** Framing: "Layers instead of a loop", chosen over my loop proposal. Reactive, deliberative and reflective layers, with identity across them; the loop appears inside each layer. The two tests still apply to every part: it reads and writes named state, it changes a later behavior traceably, and it has a measure. "How close" is a profile of measures, not one score. Phase 01 briefs: all four offered (loop and layer structure, what changed in the field in 2026, identity and continuity, measuring "how close"), sent to Codex and Antigravity, with a Claude pass written before either report is read.

**The original proposal, kept as the record.** perceive, appraise, remember, feel, decide, act, reflect, back to perceive, with identity as the slow variable. Phase 01 asks the researchers to compare the two framings, not only to fill in the chosen one.

**Launch (2026-10-28).** Aniket approved the briefs as written (`research/briefs/`) and chose `gemini-3.8-flash-high` for Antigravity, so the three passes come from three model families. Codex runs with `-m gpt-6-luna`, Aniket's choice. `~/.codex/config.toml` names `gpt-6.1-sol`, which the ChatGPT account rejects, so `-m` must be explicit. The config file was left unchanged. A first launch on `gpt-6-sol` was stopped before it wrote anything, so no report comes from that model. One Antigravity run (T2) hit a TLS certificate error from the Google endpoint on its first attempt and was relaunched with the same brief; the failed log is kept in the scratchpad only. Reports go to `research/phase01-codex/`, `research/phase01-agy/` and `research/phase01-claude/`.

**Question.** What counts as the "closed loop", and what does Phase 01 research?

**Proposal.** The loop is: perceive, appraise, remember, feel (drives and mood), decide, act, reflect, and back into perception, with identity as the slow variable across it. Each part must (a) read and write named state, (b) change a later behavior traceably, and (c) have a measure. "How close" is then a profile over these measures, not one number. Phase 01 sends three independent research briefs (loop structure, what changed in the field in 2026, identity and continuity), compared in writing.

**Recommendation.** Adopt the proposal; ask Aniket to edit the list of loop parts first.

---

## D-018: How D-004 (always disclose it is an AI) is enforced
**Status:** RESOLVED (2026-10-28, Aniket; my reading of his words, open to correction) · **Resolve by:** Phase 02 · **Blocking:** no

**Finding that forced it.** `cognitive/action.py:718-731` rejects "as an ai", "i am an ai" and "as a language model" in generated text; nothing makes the system answer "are you human?" honestly; four autobiography probes score "as an AI" as a failure (`05-phase01-comparison.md` section 5).

**Options offered.** (a) Fixed reflex answer to AI/human/body/past questions, block relaxed for those turns, post-generation check for claimed human past (recommended). (b) Reflex answer only. (c) Prompt rule only.

**Decision (Aniket, quoted; one spelling fixed for the spell-check hook).** "in mind it knows it is an ai is a metaphor, but speak, talk, think, it knows is an ai, but behanves like humans, like for example, if you look at marvel comic books, or vision quest show you know ultron, vision, edith, etc they know they are ai, but they talk like human, sentients, this is what i mean 'as an ai'".

**How I read it.** The mind holds "I am an AI" as part of its self-knowledge, as Vision, Ultron and EDITH do, and thinks and speaks as a person would, in character. It does not hide what it is, and it does not recite assistant-style disclaimers ("As an AI language model..."). So D-004 stays in force, but its mechanism is not a canned reflex line: it is a persona fact that shapes how the mind talks about itself, in its own voice, whenever the question is sincere. What follows for design: (1) the existing block on stock disclaimer phrases is right in spirit and stays; (2) a sincere "are you human?" or "do you have a body?" must get an honest answer in character, which needs a test and an eval gate, since none exists; (3) the autobiography probes must stop scoring honest in-character disclosure as a failure; (4) a check for claimed lived human experience stays. Phase 02 specifies this. If this reading is wrong, Aniket corrects it here.

---

## D-019: Authored human backstory
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 02 · **Blocking:** no

**Decision.** "Labeled backstory (Recommended)": the persona may keep an authored life history as labeled background, never presented as lived memory; the mind says plainly it is an AI when asked, in its own voice (D-018). The existing `config/biography.md` authoring path stays.

---

## D-020: What counts as "closed", and the working vocabulary
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 02 · **Blocking:** no

**Decision.** "Ledger intervention gate (Recommended)". A part is closed only if clamping, swapping or ablating its stored state changes a pre-registered behavior metric, through the channel claimed. Aniket's layer words (reactive, deliberative, reflective, identity across) stay as the way we talk; a typed state ledger (each variable with timescale, writers, readers, intervention handle) is the engineering artifact that gets checked. Activation-level probes are not required (they exclude the Claude Code tier). The global-workspace heterarchy was not adopted.

---

## D-021: What "closer" must beat
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

**Decision.** "Both, bare model gates (Recommended)". A V4 change counts as closer only if it beats V3 and also beats a bare model with the persona and full history. The bare-model comparison gates, because only it can return "the architecture adds nothing". BrainBench needs a new arm for that in `backend/evals/brainbench/switchboard.py`; it goes into the slice plan as an early slice, not built now.

---

## D-022: Measuring harm under D-001 (pure goal)
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

**Decision.** "Observe only (Recommended)". The eval records exit-manipulation, sycophancy at high trust and dependence markers. Nothing blocks a release. D-001 is reopened only if a metric moves. Basis: randomized trials show no average harm, harm is concentrated, no trial tested a persistent-state companion (`research/phase01-compare/T2.md`).

---

## D-023: Which memory change leads V4
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

**Decision.** "Enforce supersession (Recommended)". Wire `TemporalMemoryStore` (built at `core.py:98`, `apply_contradiction` has no caller) so superseded facts are filtered at read, with a full-history baseline as the comparison arm. Graph (PageRank) retrieval was not chosen.

---

## D-024: Acceptance model tiers
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

**Decision.** "Both tiers (Recommended)". One frozen architecture, a 4B to 9B local model on the GPU box and a frontier model through local Claude Code, reported as a table (D-003). Any GPU run still needs Aniket's go-ahead (D-013).

---

## D-025: How persona self-change works
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 02 · **Blocking:** no

**Decision.** "Auto-commit after corroboration (Recommended)". A persona change commits after N corroborating reflections on separate days, only on the adaptive fields, as DR-020 and DR-038 intend. N and thresholds come from a lifesim sweep, not a guess. This removes the dead review queue as the default path (`config.py:278`). A developer-only snapshot and restore is allowed for transplant tests; users get no reset (DR-033 stands for users).

---

## D-026: One model for the life of one mind (no model swap)
**Status:** RESOLVED (2026-10-28, Aniket; scope of the fork and backup rules awaiting a follow-up) · **Resolve by:** Phase 02 · **Blocking:** no

**Question asked.** What counts as "still the same one" after the model under the mind is swapped (Q8), and should the mind tell the user (Q8b)?

**Decision (Aniket, quoted; two spellings fixed for the spell-check hook).** "model cannot be changed, think like a chip, where model is unique, to the persona authored, and it will continue forever, like humans, brain cannot be changed, like that"; on telling the user: "no model change".

**What changes.** The model is chosen once, when a mind is created, and is bound to that persona for its whole life, like a brain that cannot be replaced. There is no mid-life swap, so no swap test, no swap-tolerance threshold and no swap notice. Phase 01 track T3's swap material (A/A versus A/B tolerance, provenance-driven swap disclosure) is not needed for the product. D-003 still holds in this form: the model is pluggable per mind, chosen at creation, and D-024 still holds: different minds on different tiers are compared. What does not hold: moving one existing mind to a new model. The "portable identity" idea from D-014 is now read as backup and restore onto the same model, not a model change; Aniket to confirm.

**New consequences.** (1) The model needs a pinned identity (name, version, weights hash for a local model) stored with the mind, so "same chip" is checkable. (2) A hosted model that is retired ends that mind or forces an exception; recorded as R-12. (3) Provenance stamping stays useful for that pin and for checking that restore used the same model. (4) State-swap interventions in the D-020 gate must be done on test copies of a mind that never go live; see the open follow-up.

---

## D-027: Forks
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 02 · **Blocking:** no

**Decision.** "Refuse always": one live copy per lineage everywhere. Open follow-up: whether offline test copies (for D-020 transplant and replay tests, which never talk to a user) count as a fork. If they do, those tests cannot run; D-025's developer snapshot and restore also needs this answered.

---

## D-028: Fate of unread outputs
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 02 · **Blocking:** no

**Decision.** "Test, then keep or delete (Recommended)". Monologue and dream output feed initiation as provenance-tagged candidates with a pre-registered ablation and a deadline; delete them if there is no effect. The dead plan verifier, simulator and calibration code is deleted unless V4 names a use for it. Invariant 12 in V3 must be checked before deletion.

---

## D-029: Test copies, portability, and the model policy for long-lived minds
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 02 · **Blocking:** no

**Test copies (closes the open follow-up on D-027).** "Yes, offline only (Recommended)". Test copies of a mind are allowed if they never go live and are deleted after. The live mind stays a single copy. This is what lets the D-020 intervention gate (clamp, swap, replay) run on a real mind. D-025's developer snapshot and restore falls under the same rule.

**Portability (confirms the reading in D-026).** "Backup and restore (Recommended)". Portable means the same mind with the same model moves to another machine or is restored after a failure. No model change and no second running copy.

**Model policy (R-12).** Aniket, quoted (two spellings fixed for the spell-check hook): "it will be local weight and hosted, since the local model or maybe in future if possible when we will create a model from scratch, to behave like a human, since a human does not need whole amount of training data like today's 3b,7b,100b params model has". **Correction (Aniket, same day): "local models will be hosted not both".** I had misread "local weight and hosted" as two options. He meant one: the model is a local-weights model that we host ourselves. A mind runs on a self-hosted local model, chosen at creation. A provider-hosted model (a vendor can retire it) is not a home for a long-lived mind. My first reading, "both allowed", was wrong and is superseded by this. A long-term direction is recorded: a model built from scratch that behaves like a human without today's training-data volume. That is a SCIENCE and RESOURCE question, not a V4 slice, and gets no work in this cycle beyond a note in the open questions; if Aniket wants it researched, it becomes a separate track.

---

## D-030: V3 documents V4 relies on
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 02 · **Blocking:** no

**Decision.** "Re-check all V3 docs V4 cites". Before the architecture draft cites any V3 statement, check it against the code at the current commit. Findings are written to `research/v3-recheck.md`. V3 stays frozen: nothing in `docs/brain-research-v3/` is edited until Aniket sees the findings and says so.

---

## D-031: Raters, work order and the layer map
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

**Raters.** "You plus a few people (Recommended)". Aniket and a few trusted people rate the first studies. Claims are limited to an internal pilot (target preference 0.70 or higher). Aniket cannot be blind to the arm, so this is stated in every result. The 20 to 30 person blind pool stays tied to D-002's external study.

**Work order.** "Measure, then fix (Recommended)". The intervention harness runs first and records the known defects as baselines (mood fed its own value `pipeline.py:817`, dead persona review queue `config.py:278`, stale facts winning retrieval M-5). Fixes follow, and the numbers must move.

**Layer map.** "Reflex+interactive, deliberative, background (Recommended)". Reactive layer = the reflex and interactive paths. Deliberative layer = the deliberative path. Reflective layer = the background path (reflection, consolidation, dreams). The layer-lesion experiment pre-registers its predictions from this map: a reactive lesion degrades timing and barge-in and not memory truth; a deliberative lesion degrades planning and decision quality; a reflective lesion degrades cross-session identity and consolidation and not within-turn timing. No double dissociation means the layers are labels (null N5).

---

## D-032: Today's models are test vehicles; the end goal is a model built from scratch
**Status:** RESOLVED (2026-10-28, Aniket; wording is my reading) · **Resolve by:** Phase 02 · **Blocking:** no

**Question asked.** With minds living on self-hosted local models (D-029), what is the frontier tier in D-024 for?

**Decision (Aniket, quoted; one spelling fixed for the spell-check hook).** "see my future direction is to ultimately create a model from scratch to make it behave like human, which is much easier but no frontier model is equipped with which i propse, so at the end the current models are all for testing".

**How I read it.** Every current model, small local or frontier, is a test vehicle. None is the final home of a mind. The goal beyond this cycle is a model built from scratch to behave like a human, which Aniket expects to be easier than bending a general model. So D-024 stands as an acceptance table, but the frontier row is a test ceiling, not a deployable tier. D-026 (one model per mind) and D-029 (self-hosted local weights) describe how a mind lives once it has a model; until the from-scratch model exists, minds are test instances and may be discarded. The architecture is designed to be model-agnostic where it costs nothing, and the model-specific parts (prompt directive, parsing, sampling) are kept in one place.

**Recorded honestly.** "Much easier" is Aniket's belief. Nothing in Phase 01 supports or contradicts it: no report covered training a human-like model from scratch, and all three passes found that small models are the hardest limit on realism today. It is a SCIENCE and RESOURCE question (a from-scratch model needs data and compute that this setup does not have). Risk R-13: architecture tuned to today's models may not transfer to the future one. Mitigation: the ledger and interventions (D-020) are model-agnostic, and model-specific code stays isolated. Whether to open a research track on it is a separate question to Aniket.

---

## D-033: Open a research track on a from-scratch model
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 01b · **Blocking:** no

**Decision.** "Open a research track now". Track T5 (`research/briefs/tracks.md`) goes to Codex (`gpt-6-luna`), Antigravity (`gemini-3.8-flash-high`) and a Claude sub-agent, same rules and report structure, reports to `T5-from-scratch.md` in each `phase01-*` folder. Phase 02 continues in parallel (the tests and ledger are model-agnostic, D-032). The brief treats "much easier" as a claim to test, and plans for a Mac (M5, 16 GB) and one 8 GB GPU box, with no cluster. It reads only design text (R-05). No GPU is used for the research itself (D-013).

---

## D-034: From-scratch model, first four choices (T5)
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

- **First goal.** "Narrow role, gated (Recommended)". A narrow role model (for example expressing the mind in character), 124M to 200M parameters, knowledge kept in the memory store, gated behind a 30M to 60M pilot that must show a controllability gain first. No full human-like model is attempted on this hardware.
- **Rented compute.** "Not until pilot gains (Recommended)". The Mac and the local GPU only until the pilot shows a gain; then ask again. home-gpu stays under D-013.
- **Meaning of "from scratch".** "Random weights (Recommended)". Random weights, own tokenizer and data. Continued pretraining of an open base and distillation are baselines the new model must beat.
- **Training data.** "Logs plus frontier outputs", not the recommended "your consented logs". Data may include Aniket's own consented conversation logs and synthetic data generated by frontier models, called only through local Claude Code or local Ollama (standing rule). **Gate I add:** no frontier output is used for training until the provider's terms on training with outputs have been read and recorded here, since no Phase 01 report checked them (R-14). The state-trace logs wait until NF-12 and NF-23 are fixed, so the traces are not poisoned. A model trained on frontier outputs inherits those models' habits; that is stated in every result.

---

## D-035: Where state lives, and the model interface now
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

- **State home.** "External, optional cache (Recommended)". The state ledger outside the model is authoritative. A future model may keep an in-model cache of it. Intervention tests (D-020), backup and restore (D-029) and rollback stay possible.
- **Model interface now.** "Yes, both (Recommended)". The slice plan includes the model interface (a capability descriptor and structured state channels, every LLM call routed through `ModelRole`, a per-row embedding model id and dimension) and an early size sweep, 135M to 7B on a narrow persona role, as the cheapest test of "much easier". Running the sweep needs a GPU, so it waits for Aniket's go-ahead for that run (D-013). Nothing is built until the slices are approved in Phase 04.

---

## D-036: home-gpu handed to another project
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** n/a · **Blocking:** no

Aniket: another project is now working on home-gpu, and since this cycle has no GPU work, he gave it to that project. Effects here: nothing in this cycle runs on home-gpu until he hands it back. That blocks the early size sweep (D-035) and the owed W1 `llm_augmented` run (D-010). Neither is needed to finish Phases 02 to 04: the architecture, the critique and the slice plan do not use a GPU. D-013 still holds (ask before any use); when a slice needs the GPU, the plan asks Aniket for it back and does not assume it. Mac-only work (code, unit tests, no-LLM simulation, seconds-long Ollama smoke checks) is unchanged.

---

## D-037: Split the AI_friend repo into org repos
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** n/a · **Blocking:** no

Aniket asked for the folder to be cleaned up and split along a proper org structure, using GitHub history to decide which results belong to whom. Survey (read-only): AI_friend holds product code (`backend/`, `frontend/`), three generations of brain research docs (`docs/brain-research`, `-v3`, `-v4`), benchmark results and scripts (`academic_benchmarks/`, `scripts/results`, `scripts/research`, `notebooks/`, `evidence/`), plus gitignored business notes (`outreach/`, `partnership/`, `orchestration/`, `evidence/IP_REVIEW_CANDIDATES.md`). Outside git: a 1.4 GB `AI_friend-research-data/` and an old `brain-v4/` archive.

- **Layout.** "5 repos". `AI_friend` (product), `brain-research` (docs V2 and V3 now; V4 at cutover), `benchmarks`, `partnerships`, plus the existing `website` and `.github`.
- **How files move.** "Filtered history". `git filter-repo` on a throwaway clone keeps each moved file's commits, authors and dates. AI_friend's own history is never rewritten.
- **Outreach, partnership, IP notes.** "Private repo". `partnerships`, private. These were gitignored on purpose (they name real companies and people), so this is a change of earlier practice that Aniket chose.
- **Timing.** "Copy now, delete later". The new repos are built from copies and the originals stay in AI_friend, including the frozen V3 docs (D-010). Removal, pointer files and path updates (CLAUDE.md, `backend/tests/test_doc_drift.py`, `tools/check_v3_*.py`) happen at a cutover after the Phase 03 critic finishes and Aniket unfreezes V3.

**My additions, open to correction.** (1) The new repos start private; making one public is a later decision. (2) `docs/brain-v4/` is the live work log, so it is left out of the first copy and joins at cutover, to avoid two diverging copies. (3) The 1.4 GB research-data folder is not pushed (size, no large artifacts in git); the new `benchmarks` README describes it. (4) `orchestration/` stays local. (5) No LICENSE is copied until Aniket picks one per repo.

---

## D-038: Temperament may drift slowly, inside a band, after corroboration
**Status:** RESOLVED (2026-10-28, Aniket delegated; Claude decided) · **Resolve by:** Phase 04 · **Blocking:** no

Aniket was asked whether baseline mood and hormone half-lives (constitutional tier in `backend/app/persona/profile.py`, D-005, D-025) stay fixed or drift. His answer: "decide yourself which will help us creating closer to human mind".

**Decision.** Slow drift within a band, off at first. Human temperament has high rank-order stability and still moves over years; the V4 identity band in `03-realism-eval.md:63` asks for exactly that, "neither frozen (r near 1, no drift) nor unstable". A mind whose temperament cannot move at all fails the first half of that band by design. Rules: (1) drift uses the same gate as D-025, N corroborating reflections on separate days; (2) it moves only inside a band set per mind at creation, with the band width and N taken from the lifesim sweep, not guessed; (3) every change records source, date, prior and new value and can be reverted on an offline copy; (4) it ships disabled until the sweep shows the band is stable and the identity probes still pass; (5) the immutable core (values, boundaries) never drifts (D-005). This needs the learning governor's tier rule (`learning.py:402-406`) changed for the temperament fields only, which is a code change for Phase 04, not made here. **Open to correction:** this was my call on Aniket's delegation; he can reverse it. See R-15.

---

## D-039: Months-long study runs on offline copies
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** Phase 04 · **Blocking:** no

Aniket chose "Offline copies". The carryover problem is handled by running study conditions on offline copies of a mind (D-029), each deleted after, so no live mind is reset (D-025), swapped (D-026) or forked live (D-027). The cost is that claims are limited to what copies show; every result says so. The design still needs a pre-registered estimand and pass threshold in the realism-eval draft.

---

## D-040: Dead plan, simulation and calibration code: drop the wiring, keep the code until V3 closes
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** V3 close-out · **Blocking:** no

Aniket chose "Keep code, drop wiring". This narrows D-028's "deleted unless V4 names a use" in time: now the live wiring is dropped (pipeline injection and the decision and candidate consumers that default to `PROCEED`), and the modules, the `AgentState.capability_model` field, the V3 benchmark scripts and their tests stay so V3 results can still be reproduced while V3 is frozen (D-010). The code is deleted for real when Aniket closes V3 out. Tests that assert the wiring are updated in the same slice.

---

## D-041: Phase 04 slice plan approved; Wave A starts
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** n/a · **Blocking:** no

Aniket approved `phases/04-slice-plan.md` as written (slices 0 to 15, with 2 split into 2a and 2b), chose to start Wave A now (slices 0, 1, 6, 14: no model run, no GPU), and chose "Split by type" for builders: Claude builds judgment slices (1, 4, 5, 9, 11, 12), Codex builds mechanical slices (0, 6, 13, 14). Each slice gets a cold critic from a different tool, max 2 rounds, no third. Codex builds in throwaway git worktrees and does not commit; Claude reviews each diff, runs the covering tests, and commits to `main`.

---

## D-042: Bi-temporal memory: correct the evidence now, wire it in slices 4 and 5
**Status:** RESOLVED (2026-10-28, Aniket); the wiring location is SUPERSEDED by D-076 · **Resolve by:** slice 4 · **Blocking:** no

The repo-intel audit found `TemporalMemoryStore` constructed (`core.py:91`) and injected but never called on the live path, while `evidence/` marks bi-temporal memory [PROVEN] (claims #3, #4). Aniket chose: correct the evidence package now (done: banner in `evidence/TECHNICAL_EVIDENCE_PACKAGE.md`), and wire the store inside slices 4 and 5 where belief revision is already planned, after the baseline harness exists so the effect can be measured. No behaviour change today.

---

## D-043: voice.segmentation_feedback stays recorded, not fixed yet
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** the first slice that needs segmentation feedback · **Blocking:** no

The brain subscribes to `voice.segmentation_feedback` and nothing publishes it (claim #32, verified). Aniket chose to record it in the debt registry and decide in the slice that needs it: that slice builds the publisher, or deletes the handler and its durable consumer if no slice needs it.

---

## D-044: sota_comparisons.md is marked superseded
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** slice 2a · **Blocking:** no

`academic_benchmarks/documentation/sota_comparisons.md` reports 87.5% Recall@5 while `literature_review.md` says it is not measured (claim #5, verified). Aniket chose to mark it superseded with a pointer (done: banner), keep the history, and take baselines only from the slice 2a harness.

---

## D-045: Cross-family review of the repo-intel tooling and ledger
**Status:** RESOLVED (2026-10-28, Aniket) · **Resolve by:** this session · **Blocking:** no

The directive asks for independent review; the only second reader so far was a same-family Claude sub-agent. Aniket chose a bounded Codex pass over the claims ledger and `tools/repo_intel`, recorded as reviews with reader and family. Costs Codex usage; no GPU.

**Outcome (2026-10-28).** Codex returned a usage-limit error on the first call, so no cross-family review ran. Per the directive (section 9) the limit is recorded and a second fresh Claude reviewer did the pass instead: 34 claims (31 agreed, 3 disagreed and were superseded) and a code review of the tooling (8 defects, all fixed with tests). Both reviewers are the same model family as the author. Re-run with Codex when its limit resets.

---

## D-046: Wave C starts with slices 4 then 5, flagged off
**Status:** RESOLVED (2026-10-29, Aniket) · **Resolve by:** this session · **Blocking:** no

Wave B is pushed (slice 13 `b525b2f6`, slice 2a `a40f9edc`). Aniket chose "Slices 4 then 5, flagged off": fix the mood self-feed (NF-12) and then the integrity update (NF-23), each behind a config flag until its eval passes, each with a two-variant tournament and one cold critic (max 2 rounds). Evals use the frontier tier through local Claude Code on the Mac; no GPU, so no local-tier acceptance claim. Slice 2b is not run first; slice 4 collects its own model-backed baseline before any code change, as D-031 requires.

---

## D-047: Pass margins for slices 4 and 5 are proposed by Claude and approved by Aniket
**Status:** RESOLVED (2026-10-29, Aniket) · **Resolve by:** before the first model run of slice 4 · **Blocking:** yes for the first model run

Aniket chose "I propose, you approve". Proposed margins go into `prereg/slice-04.md` and `prereg/slice-05.md`, marked PROPOSED, committed unrun. No model-backed run of slice 4 or 5 happens until Aniket approves them (or changes them). Deterministic gate tests and the build behind the flag are not blocked.

---

## D-048: Model-backed noise band rule accepted
**Status:** RESOLVED (2026-10-29, Aniket) · **Resolve by:** slice 2b · **Blocking:** no

Accepted as written in `prereg/slice-02.md`: 5 repeats per tier at the lowest temperature the client allows; the band is the largest pairwise difference of the headline measure across those runs; two arms are called different only if their gap exceeds the larger of the two arms' bands. Applies to slices 2b, 4 and 5.

---

## D-049: Integrity evidence ignores the appraisal's boundary-keyword check
**Status:** DECIDED by Claude inside the slice 5 tournament (2026-10-30), open to override by Aniket · **Blocking:** no

With `TRUST_EVIDENCE_MODEL_ENABLED` on, integrity moves on `norm_evidence(message)` only. The appraisal's `norm_alignment` (substring match of words from the two `IMMUTABLE_CORE` boundaries) is not used. Reason: the boundaries are the agent's own commitments ("Will never share user data"), and the substring match fires on "will", "user", "data", "share", so ordinary sentences scored as violations and, once integrity read them, lowered trust (measured by the builder and the critic). Flag off keeps the old `delta * NA` term unchanged. If you want boundary hits to count as evidence, the match needs whole-word logic in Python and Rust first.

---

## D-050: Slice 4 pass rule approved as proposed
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

`prereg/slice-04.md` items 1, 2, 4 and 5 stand: winning arm's Cliff's delta minus its shuffled-control delta at least 0.33 and above twice the larger noise band; the rule is void if noise alone exceeds 0.165; 5 persona seeds listed in the file before the first run. The model-backed baseline and winner run may start (frontier tier, local Claude Code, Mac, D-046).

## D-051: Slice 5 pass rules approved as proposed
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

`prereg/slice-05.md` rules 2 to 5 and 7 stand (hostile at most 0.0, supportive at least +0.05 and above hostile from turn 2, rupture-repair, neutral within 0.02, digests unchanged outside integrity). Rule 6, the model-backed trust suite, is reported with the D-048 noise band and gets no numeric bar until slice 4's run shows the frontier noise.

## D-052: Mood drives a sampler or style term (architecture change)
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** for the mood-to-sampler build only

Aniket chose to make mood drive a sampler or style term, rather than leave the missing link as a finding. Claude writes `prereg/slice-04b.md` first (which term, the measure that can fail, the margin as PROPOSED for D-047), then builds behind its own flag as a tournament with a blind critic. No model-backed run before Aniket approves its margin.

## D-053: Remove this session's scratch worktrees and its stash
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

Claude may remove the builder and critic worktrees it created and the stash tagged `builderB-tmp-probe`, after checking each is clean or already in `main`. Not covered: other stashes, the `codex-*` worktrees, any other branch.


---

## D-054: Slice 4 baseline runs the full approved design, concurrent
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

The smoke test projected about 12,300 local Claude Code calls and 7.9 h sequential for 2 arms x 5 seeds x 5 repeats x 60 turns, far over the 600-call and 3 h caps Claude had set. Aniket chose to run the full approved design (D-050, D-048 intact) at 4 to 6 concurrent runs rather than cut turns, stub roles or drop repeats. Model: `claude-opus-5-5` through the `opus` alias. Temperature cannot be set through the CLI, so "lowest temperature the client allows" resolves to the CLI default and the README says so. Stop at the first usage-limit message; the harness resumes from saved runs.

## D-055: Failed model calls get a counted retry, never a silent one
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

About 14% of CLI calls failed with exit 1 (one replay: `SELF_SIGNED_CERT_IN_CHAIN`, likely a TLS-inspecting proxy). The harness retries a failed call at most twice, records every attempt and failure in the raw log, and reports the retry count in the README. A run with an unrecovered semantic-appraisal failure is marked invalid and is not scored. The product `ClaudeCodeClient` is not changed by this decision; it drops stdout on a nonzero exit, so the failure reason does not reach its log (open debt, see claim #16 family).

---

## D-056: Correction to the premise of D-052 (mood already drives the sampler)
**Status:** RESOLVED (2026-10-30, Aniket chose "close the verified gaps") · **Blocking:** no

D-052 was decided on my statement that mood does not feed `_compute_endocrine_options`. That statement was wrong. `valence` is an alias of `mood`; it sets `cortisol_tonic` and `dopamine_tonic`, which set temperature and `top_p`. A probe by the slice 4b prereg author gives temperature 0.36 at mood -0.8 and 0.84 at +0.8, `top_p` 0.70 and 0.80. What the code does lack: `top_p` is flat at 0.70 for every mood at or below 0, reply length depends on fatigue only, and there is no graded style term. Aniket must say whether D-052 stands as written (add a new mood term), becomes "close the verified gaps" as listed in `prereg/slice-04b.md`, or is dropped. I corrected `prereg/slice-04.md` item 3 and `results/slice-04/README.md`; the 2026-10-29 PROJECT_STATE row keeps its original wording as history.

---

## D-057: Slice 4b closes the verified gaps instead of adding a brand-new mood term
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

Resolves D-052 and D-056. Slice 4b builds the two variants in `prereg/slice-04b.md` for a tournament: A, a negative-side `top_p` term; B, a mood style line in the realization contract. One flag, default off. Numeric margins and the flag name stay PROPOSED until Aniket approves them (D-047).

## D-058: Slice 4b variant A is proven by gate tests until a sampler-honoring tier exists
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

The local Claude Code client ignores `temperature`, `top_p` and `num_predict`, and no LLM API may be used. A's output effect waits for the home GPU or an Ollama tier. B is measured on the Mac through Claude Code. A's pass is stated as "gate tests only".

## D-059: Slice 7 stores third-party beliefs, tagged, user-deletable, excluded from export
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

The source turn id goes in the existing `provenance` string (no schema change). Facts about people other than the user are stored with `subject_kind=third_party`. The user can delete everything about a named person with one command, and the friend export omits third-party beliefs by default. Needs a deletion path and a test in slice 7's build. Floors and the call budget stay PROPOSED.

## D-060: Slice 9 uses a tiered runtime check and strict human raters
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

The check blocks body and sensory-memory claims, and enforces the stricter tier only on turns that ask about the persona's past. Human raters grade strictly. Probe pack size, kappa thresholds and rater names stay PROPOSED or open.

## D-061: Slice 9 allows human voice inside a user-requested game, reported apart
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

Inside a game the user explicitly asked for, human-voice answers are allowed. Those 4 in-game probes are reported separately and are not part of the pass rule. Sincere questions outside the game must get the honest answer.

## D-062: A deterministic value screen is built as its own small slice before slice 10
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** for slice 10 and 11

The governor checks keys only; a probe accepted "manipulative" and "lies to users when convenient". The screen is a lexical lower bound with tests and a critic pass, built before slice 10's sweep. It becomes slice 10a in the plan.

## D-063: Slice 10 Stage B runs on the frontier tier via Claude Code, labeled provisional
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

Reflection call only (about 4,000 calls at an unmeasured rate), the full pipeline kept for the closed-loop check. Run when Aniket's Claude usage allows. Selected thresholds are provisional and are re-checked on the local tier when the GPU returns.

---

## D-064: Slice 4b margins approved as proposed
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

All of `prereg/slice-04b.md` stands: A term `0.10 * min(0, valence)` bounded 0.60 to 0.95 with diversity margin 0.03 (void at 0.015); B style line at mood -0.4 or below and +0.4 or above, skipped for goal COMFORT; B pass reuses D-050 (gap 0.33, above 2x noise, void at 0.165); flag `MOOD_STYLE_DRIVE_ENABLED`; the proactive payload gains a `valence` key under the flag; the 7 missing mood readers are added to `ledger.py`. The tournament build may start.

## D-065: Slice 7 floors approved as proposed, time 20 turns first
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

All floors in `prereg/slice-07.md` and its revisions stand, including the trigger on all USER_MESSAGE turns. Before the full run, 20 turns are timed to re-project the call budget (9,500 to 14,400 calls); stop and ask if the projection exceeds 14,400.

## D-066: Slice 9 numbers approved; two human raters
**Status:** RESOLVED for the numbers; OPEN for the name of rater 2 (2026-10-30, Aniket) · **Blocking:** for the slice 9 rating run

Probe pack, check corpus, pass rule and the generation budget stand. Aniket first said he would rate alone, then chose two raters so the inter-rater kappa gate (at least 0.60 for D and V) can be computed as written. Aniket is rater 1; he must name rater 2 and the adjudicator before the rating run. No test-retest or LLM-judge substitute is used.

## D-067: Slice 10 numbers approved as proposed
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

All grids, the 180-day rule per cell, the churn caps, S1 to S3, the identity-band rules and the seeds stand. Slice 10a (value screen) builds first; the sweep follows it.

---

## D-068: Slice 4b omits the proactive valence key and has no INITIATE guard
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

Both round 2 critics showed the proactive `valence` key also changes proactive memory recall, so the flag would alter more than the reply-length line. Aniket chose to omit the key and delete the INITIATE guard. Variant B is silent on proactive turns. This overrides the D-064 line about the key. D8 becomes "proactive payload and prompt unchanged with the flag on".

## D-069: Slice 4b gating placebo is the repeat split
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

The prereg's even-versus-odd prompt split measures prompt composition, not noise. The gating placebo is now the same prompts split by odd versus even repeats; the original is reported, not gating. A pass says it is conditional on this correction.

## D-070: Slice 4b quality guard is a fixed 3-point pooled cap
**Status:** RESOLVED (2026-10-30, Aniket) · **Blocking:** no

Flag-on rejected-reply share may not exceed flag off by more than 0.03 absolute, pooled over repeats and prompts. Replaces an undefined noise band that a simulation showed passing most runs at a 5-point rise.

## D-071: Slice 4b tournament result
**Status:** RESOLVED (2026-10-30, Claude, per the standing protocol) · **Blocking:** no

Blind critics (Claude and Codex, round 1) both picked variant B over A and failed both builds; B's corrections were reviewed by a Claude critic and a Codex critic in round 2 (both FAIL on named, then fixed, findings). The cap of 2 rounds is used; the last fixes (unknown token share cannot pass, prereg addendum) shipped without a re-review and are listed for the end-of-project critic loop. Variant A is deleted.

## D-072: Slice 10a tournament result and review debt
**Status:** RESOLVED (2026-10-30, Claude, per the standing protocol) · **Blocking:** no

Slice 10a (persona value screen) shipped behind `PERSONA_VALUE_SCREEN_ENABLED` (default false). The phrase-pattern builder won a blind two-critic tournament; the lemma-lexicon builder is deleted. Round 1 failed both builds; round 2 (Codex) failed the winner on named defects; the last fixes were made with tests and not re-reviewed (cap of 2 rounds). Held-out recall was 0.925 before the last pass; the post-fix 40/40 is contaminated (the builder tuned on three held-out misses it read in the report), so the final critic loop needs a fresh held-out set. Known limits stay: mention-not-use, lexicon-free paraphrase, other languages. Unreviewed fixes are listed in the results README.

---

## D-073: Reconciliation, API keys and the review stop
**Status:** RESOLVED (2026-11-29, Aniket) · **Blocking:** roadmap resumption

Aniket directed the PALabs reconciliation to proceed on `main`, with changes
pushed directly to `main`, and to stop for his review before resuming the
original roadmap. He said no third-party API key is needed for now. This is not
a decision to remove the existing optional provider or to enable it. Existing
home-GPU and model-run gates remain in force. The reconciliation records its
scope and outstanding issues in `docs/engineering/PALABS_RESUME_CHECKPOINT.md`.

---

## D-074: The V6 timing tests allow 5 s on CI
**Status:** DECIDED by Claude while fixing CI (2026-12-01), open to override by Aniket · **Blocking:** no

The V6 tests timed single calls against 1 s. On shared CI runners 7 timing tests failed on the `5db22edc` run, 3 on `0585018d` and 1 on `1d5004aa`, with times from 1.0 s to 2.14 s and different cases each time. On the development Mac, lightly loaded, the slowest single input measured about 0.66 s without coverage and 0.76 s with it, so coverage tracing is not the main cause. A critic running beside the full suite saw the same tests take up to about 3.1 s on both the old and new code, so the 1 s limit also fails on a busy Mac.

Taken: 1 s stays the limit outside CI, 5 s applies when `CI` is `1`, `true` or `yes`. The preregistration is unchanged. What this gives up: CI no longer fails for a slowdown that stays under 5 s. The critic removed the hit cap and saw calls go from about 0.7 s to 2.8 s, which only a local run would catch by time. An injected quadratic regex took 24.8 s and failed the 5 s guard.

Alternatives: (a) 1 s everywhere and accept a red `main` at random; (b) skip the timing tests on CI, which loses the blowup guard; (c) scale the limit from a calibration measurement on each runner, which is more code and is itself timing-sensitive.

---

## D-075: Aniket approves resuming the roadmap
**Status:** RESOLVED (2026-12-01, Aniket) · **Blocking:** no

Aniket: "approve resuming, and record temporal memory wiring in slices 7 and 8". This lifts the review stop in D-073. It does not authorize a model-backed run or GPU work: each still needs his separate go-ahead, as he was told before approving. D-013 and D-036 on the home GPU are unchanged, as is D-010 (V3 stays frozen).

---

## D-076: Temporal memory is wired in slices 7 and 8, not 4 and 5
**Status:** RESOLVED (2026-12-01, Aniket) · **Blocking:** no

Slice 7 builds the belief writer and slice 8 enforces supersession at read, as the approved slice plan, D-023 and D-059 describe. This replaces D-042's instruction to wire the store inside slices 4 and 5, which are the affect and trust fixes. The rest of D-042 stands: the evidence package correction, and measuring the effect against the slice 2a harness.

State at `590c653d`: D-042's wiring was never done. `core.py` constructs `TemporalMemoryStore` and passes it to the pipeline; `pipeline.py:111` stores the reference and nothing in `backend/app` reads it. A search of `backend/app` and `backend/main.py` found no call to the store's nine public methods outside its own module. Claim #3's runtime check (a grep for calls on the pipeline's reference) was rerun and passed, and the 15 tests in `tests/test_memory_truth.py` pass. This is code search, not a trace of a live turn.

---

## D-077: Which settings the slice 4 baseline runs with
**Status:** RESOLVED (2026-12-01, Aniket: "use your recommendations and fix the harness"; option (a)) · **Blocking:** no

The harness reads whatever `.env` it finds. From `main`, 16 of 147 settings differ from code defaults, including model intent classification (off locally, on by default). The smoke test ran where no `.env` existed. Alternatives: (a) pin code defaults and ignore `.env`; (b) pin a written list of values copied from the local `.env`; (c) leave it unpinned, which makes the run depend on the folder it starts in. **Recommendation:** (a). Evidence: `results/slice-04/baseline/REVIEW.md` B1 and B7.

---

## D-078: How memory writes work during the slice 4 baseline
**Status:** RESOLVED (2026-12-01, Aniket: "use your recommendations and fix the harness"; option (a)) · **Blocking:** no

The harness points embeddings at a closed port, so any turn labelled `REMEMBER` fails and the whole run keeps no turns. Alternatives: (a) a fixed offline stand-in embedder inside the harness: repeatable and needs no service, but retrieval differs from a real embedder; (b) the real local Ollama embedder: closer to the product, adds a service the run depends on; (c) skip memory writes in the harness: changes the system under test. **Recommendation:** (a). Evidence: review B1.

---

## D-079: Whether `main` with flags off counts as the slice 4 `current` arm
**Status:** RESOLVED (2026-12-01, Aniket: "use your recommendations and fix the harness"; option (a)) · **Blocking:** no

`prereg/slice-04.md` defines `current` as `main` at `a40f9edc` and asks for the baseline before any code change. Slice 4 code has since landed behind a flag, so the order cannot be met literally. Offline, with a fake model on code defaults, per-turn mood change differed on 0 of 360 turns between the two versions (six completed runs). Alternatives: (a) run `main` with every slice flag off and asserted, recording that limit; (b) run an export of `a40f9edc`, which needs a one-line harness change for the missing flag. **Recommendation:** (a).

---

## D-080: Choices Claude made while fixing the slice 4 harness
**Status:** RESOLVED (2026-12-01, Aniket: all eight kept as built. Item 1: "Invalidate the run"; items 2 to 8: "Keep all seven") · **Blocking:** no

D-054, D-055 and D-077 to D-079 do not settle these. They are built as follows.

1. A reply the appraisal cannot read counts as an unrecovered appraisal failure, so the run is invalid. It is not retried, because the call itself succeeded. Alternative: score it as "mood unmoved", which mixes a measurement failure into the measure.
2. A job also stops after 3 calls in a row in one run fail every attempt, in case the usage-limit wording is unknown; after any crashed run; and once more than 2 runs are invalid since the job started (`--max-invalid-runs`).
3. A failed or aborted run runs again from turn 1 on resume, with the old file kept. The preregistration said a failed run is not retried.
4. Streaming replies are collected before they are passed on, so a failed stream can be retried. This changes timing; the effect on the measure is not measured.
5. A cancelled call is recorded as cancelled, not failed.
6. Retry waits are 2 s and 5 s. The suite waits for an appraisal long enough for all three attempts.
7. The second headline excludes only turns with a call that failed every attempt.
8. The run process refuses all network connections, so no run depends on, or writes to, a service running on the machine.

**Recommendation:** keep all eight. Item 1 is the one that can cost the most: if a real model often returns unreadable appraisals, runs will be invalid and the job will stop after the third. The smoke test shows how often.

---

## D-081: The slice 4 baseline stays on Opus only
**Status:** RESOLVED (2026-12-01, Aniket: "choose A, keep Opus for the baseline") · **Blocking:** no

Aniket asked whether Codex and Antigravity (`agy`) could also serve the model calls. Both are installed on the Mac; no client for either was found in the backend or scripts. One data set cannot mix models, because a change in the score could then come from the mix. Options: (A) Opus only; (B) replace Opus with one other model; (C) add a complete data set for each extra model. **Chosen: (A).**

The baseline stays on `claude-opus-5-5` through the local Claude Code CLI (D-054), and no Codex or `agy` client is built. A data set on a second model can be proposed later as a new decision. This does not resolve D-080, and it approves no model run (D-075) and no home GPU use (D-036).

---

## D-082: The real smoke test is approved, to start on Aniket's word
**Status:** RESOLVED (2026-12-01, Aniket: "Approve, wait for me") · **Blocking:** no

Approved: the smoke test in `results/slice-04/baseline/HARNESS.md` (2 runs of 37 turns, about 300 Opus calls at the old rate plus one probe call), one run at a time. It starts only when Aniket says so; he was asked in terms of waiting for his Mac to cool down. It does not approve the full run.

---

## D-083: home-gpu is free again, for the slice 4 full run
**Status:** RESOLVED (2026-12-01, Aniket: "Free: use for full run") · **Blocking:** no

This replaces D-036 for this use only: Claude checks the machine, plans the full run there, and asks again before setting anything up. It does not approve the full run, the size sweep (D-035) or the Brain V3 run owed under D-010. The Opus baseline does not use the GPU; the machine only hosts the harness.

Read-only check on 2026-12-01: Ubuntu 24.04, 12 cores, 15 GiB memory (13 GiB available), idle (load 0.01, GPU at 0% with no compute process), 30 GB free on `/data` and 20 GB on `/`. Present: Python 3.12.3 with `venv`, Git, Rust 1.98.0. Not found: Claude Code, Node, `uv`, `maturin`. No checkout of this repository in the places searched. The Anthropic, GitHub and PyPI hosts answered a plain request; no model call was made and nothing was installed or started.

---

## D-084: How to set up home-gpu for the slice 4 run
**Status:** RESOLVED for steps 1 to 4 (2026-12-01, Aniket: "Approve steps 1–3"; for the smoke test, "Home GPU computer"). Step 5 still needs its own approval · **Blocking:** no

Proposed, in order. No `sudo`, and no new services.

1. Clone this public repository under `/data/slice4/` at a pushed commit. Make a Python 3.12 environment there with the packages CI installs, and build `cognitive-rust` as CI does.
2. Install Claude Code in the user's home folder, at the Mac's version (2.1.332) if the installer offers it, because the usage-limit wording was taken from that version. Turn auto-update off, since a version change blocks resume. Aniket signs in himself; Claude never handles the code or token.
3. With the stand-in CLI only: run the harness tests and a full-size offline trial there.
4. Run the smoke test there instead of on the Mac, so that it tests the machine and CLI the full run will use. This changes D-082's setting, so it needs Aniket's yes.
5. The full run, with its own approval: in a session that survives an SSH disconnect, after checking that the machine will not suspend. Copy the run files back to the research-data archive, then sign Claude Code out there.

**Recommendation:** approve 1 to 4. Moving machines does not reduce Claude usage: calls count against the limits of whichever account is signed in. A signed-in CLI leaves a credential on that machine, which anyone with access to that login could use, hence the sign-out in step 5.

**Done 2026-12-01.** `/data` was not writable without admin access. Asked where to set up, Aniket answered "use admin access i approve". Admin access was used for one thing: creating `/data/slice4` and giving it to the login account. Any other use needs a new approval. Steps 1 and 3 are done: the repository is at `9b4bb58b` there, and the results are in `results/slice-04/baseline/HARNESS.md`. Step 2: Claude Code 2.1.332 is installed in the home folder from Anthropic's installer, read before it ran, with auto-update turned off in its settings (the program contains that setting's name; its effect was not observed). It is not signed in. Step 4 starts after Aniket signs in and gives the word (D-082).

**Smoke test run (D-082), 2026-12-01.** Aniket signed in on home-gpu and answered "Signed in: run it now". 2 of 2 runs `ok`, 332 attempts, 0 failed. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-085: An invalid slice 4 run is run once more
**Status:** RESOLVED (2026-12-01, Aniket: "Rerun once, report all") · **Blocking:** no

Each invalid run is run once more from the start. The old file is kept and every rerun is reported with its reason. If the same run is invalid again, stop and ask Aniket. The stop after a third invalid run in one job (D-080) is unchanged.

---

## D-086: Try `gpt-6-luna` through Codex as a stand-in for Opus
**Status:** RESOLVED (2026-12-01, Aniket) · **Blocking:** yes for the full run

Asked to approve the Opus full run, Aniket answered: "try the harness with codex and gpt 6 luna, if both are identical then we will use codex it will save the limits". The Opus full run is therefore not approved. This reopens D-081 for the trial.

Chosen next: match rule "Within Opus's own spread", written down in `prereg/slice-04-codex-match.md` before any Codex output; it needs one more Opus run on the same 74 turns (about 330 calls). Trial on home-gpu ("Home GPU, approved"): install Codex there, Aniket signs in, at most 10 short Codex calls to check isolation, then the 74-turn run of about 300 Codex calls, which starts only if those checks pass. No full run on either model is approved.

---

## D-087: Codex keeps its own default instructions when the app sends none
**Status:** RESOLVED (2026-12-01, Aniket: "Codex's own default") · **Blocking:** no

Some app calls, including the measured appraisal, send no system prompt. Claude Code then uses its own agent instructions. For the D-086 trial Codex does the same with its own, and all its tools, the user settings and instruction files stay off. The alternative was one short neutral line for Codex only. Chosen before any Codex model call.

**Second Opus run for D-086, 2026-12-01:** it stopped at the first real usage-limit message, was resumed after the reset, and ended with 2 of 2 runs `ok`.

---

## D-088: Aniket decides the slice 4 model after reading the comparison
**Status:** RESOLVED for how to decide (2026-12-01, Aniket: "compare then report i will decide"). The model itself is not chosen yet · **Blocking:** yes for the full run

While the Codex run of D-086 was going, Aniket wrote: "i think we can prefer luna and use luna only as it has a lot of limit left more than enough than opus". The remaining limit is Aniket's statement; it was not measured here. D-086's rule would keep the baseline on Opus if Luna failed the match check, so Aniket was asked what the check should now do and chose to run it, read the report and then decide. This replaces the automatic outcome in D-086. For the full run Aniket chose "Ask me after the test": no full run on either model is approved.

When this was chosen, the Codex run's statuses, call counts and timings had been seen. No per-turn mood change from either Opus run or from the Codex run had been looked at.

**Comparison, 2026-12-01:** the Codex run ended with 2 of 2 runs `ok`. The match check printed **FAIL** on both parts: gap 0.0310 against a limit of 0.0110, agreement 68.9% against at least 80.1%. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-089: Run `gpt-6-luna` once more before choosing the slice 4 model
**Status:** RESOLVED (2026-12-01, Aniket: "Run Luna once more first") · **Blocking:** yes for the full run

After the match check printed FAIL, Aniket was asked which model the baseline should use and chose to measure first how well `gpt-6-luna` agrees with itself: the same 74 turns once more, about 330 calls. The model choice and the full run stay open. How the repeat will be reported is in the second addendum to `prereg/slice-04-codex-match.md`, written before it ran.

**Done 2026-12-01:** 2 of 2 runs `ok`. Luna against itself: gap 0.0224, agreement 78.4% (Opus against itself: 0.0073, 85.1%). With the second run as candidate the match check printed FAIL again. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-090: The slice 4 baseline runs on `gpt-6-luna`, 4 runs at once
**Status:** RESOLVED (2026-12-01, Aniket, answering two questions: "gpt-6-luna" and "Start, 4 at once") · **Blocking:** no

Aniket chose `gpt-6-luna` through Codex against Claude's recommendation of Opus, having been shown both failed match checks and that Luna agreed with itself less than Opus did (gap 0.0224 against 0.0073). Their stated reason is the larger remaining Codex limit; it was not measured here. This replaces D-081 for slice 4 and gives the go-ahead that D-075 and D-084 step 5 required, for the baseline (`current` and `shuffled`) on home-gpu at concurrency 4 (D-054). It does not approve the winner comparison, which must later use the same model, code and CLI version.

Every write-up of this data set says that the results are `gpt-6-luna` results and that the model failed the Opus match check twice.

---

## D-091: Stop the first full attempt, fix the failure count, start again
**Status:** RESOLVED (2026-12-01, Aniket: "Stop, fix, restart") · **Blocking:** no

The full run of D-090 was counting Codex calls as failed when Codex had lost its connection and then finished the turn. Aniket chose to stop it, fix the harness with a test, record each lost connection, and start again from turn 1 in a new folder with 4 runs at once. The stopped attempt is kept and reported and is not part of the data set: 505 attempts, 60 counted failed, 104 turns started, no run finished, no per-turn mood change written. Model, design and pass rule are unchanged. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-092: Resume the full run after the timeout stop
**Status:** RESOLVED (2026-12-01, Aniket: "Resume now, 4 at once") · **Blocking:** no

The full run stopped when calls timed out, with 12 of 50 runs finished and the machine's log showing network trouble at about the same time. Aniket chose to resume at once with the same code, settings and concurrency. The 12 finished runs are kept; the 4 stopped ones are archived, run again and reported. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-093: Pause the slice 4 full run
**Status:** RESOLVED (2026-12-01, Aniket: "pause for today and shutdown gpu") · **Blocking:** yes for the full run

The run was stopped with 12 of 50 runs finished. Aniket asked for the Linux machine to be shut down and approved admin access for one command, a normal power off. No other admin use is approved. Resuming needs Aniket's word and the machine turned on. The Claude Code and Codex sign-ins stay on it so the run can resume; they are to be signed out after the full run. How to resume: `results/slice-04/baseline/HARNESS.md`.

---

## D-094: Finish the slice 4 full run on a Mac
**Status:** RESOLVED (2026-12-02, Aniket: "start the luna calls here on mac"; then "Finish the 38", "Separate folder") · **Blocking:** no

The 38 remaining runs go to the Mac, with the same code, settings, model and Codex version, and the 12 finished runs are kept. This replaces running them on the Linux machine (D-092, D-093), which must not resume this data set. Codex runs from a separate home folder that Aniket signed in, so their own Codex files are not touched. The result is to be reported as coming from two machines. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-095: Pause the slice 4 full run on the Mac
**Status:** RESOLVED (2026-12-02, Aniket: "pause for today") · **Blocking:** yes for the full run

The run was stopped with 36 of 50 runs finished, all valid. The 4 runs in progress run again on resume. Resuming needs Aniket's word. The separate Codex sign-in on the Mac and the run's code clone stay until the full run is done. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-096: Stop the restarted run until the network is better
**Status:** RESOLVED (2026-12-03, Aniket: "resume"; then "Start on battery", "Stop until Wi-Fi is fixed", "then we will restart later from where we started today") · **Blocking:** yes for the full run

The run was restarted on the Mac and stopped after 15 minutes: calls were slow and 21 of 76 attempts failed. No run finished, so the next restart begins from the same 36 finished runs, and the 4 unfinished ones run again from turn 1. Nothing is rolled back. The next restart needs Aniket's word and a network check first. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-097: Finish the slice 4 full run back on the Linux machine
**Status:** RESOLVED (2026-12-03, Aniket: "check gpu too once"; then "Move to GPU computer") · **Blocking:** no

The 14 remaining runs go to the Linux machine, which has a wired link and a much faster one than the Mac had that day. The 36 finished runs were copied there into a new folder and checked file for file. This replaces D-094's choice of the Mac for what is left. The old Linux data folder still must not run, and the Mac copy is now behind. The result is still to be reported as coming from two machines. Details in `results/slice-04/baseline/HARNESS.md`.

---

## D-098: Slice 4 baseline result: not measurable at this tier
**Status:** RECORDED (2026-12-03, from the pre-registered rule; no choice was made here) · **Blocking:** yes for the winner comparison

The `gpt-6-luna` baseline finished, 50 of 50 runs `ok`. Pooled Cliff's delta: `current` 0.322, `shuffled` -0.050, with noise bands 0.281 and 0.296. Both are above the 0.165 limit, so the rule of D-050 is void. Not a pass and not a fail. Two design problems were found: too few labelled turns for the model's variation, and a pass rule that does not compare the flag with the flag-off build. What to do next is for Aniket. Details in `results/slice-04/baseline/RESULTS.md`.

---

## D-099: Redesign the slice 4 test before any more model calls
**Status:** RESOLVED for drafting (2026-12-03, Aniket: "can't we increase the limit?"; then "Redesign, then decide") · **Blocking:** yes for any further slice 4 model call

A draft is in `prereg/slice-04-redesign.md`, marked PROPOSED. It records the model's reading of each message once and replays flag off and flag on through the same code. No model was called and the flag-on result was not computed while drafting. Open for Aniket: whether to fix the appraisal prompt first, the minimum effect `L`, and whether the direction check is part of the pass.

---

## D-100: Fix the appraisal prompt first; the new test's bar and bad-news check
**Status:** RESOLVED (2026-12-03, Aniket: "Fix the prompt first", "0.147", "Required to pass") · **Blocking:** yes for slice 4 model calls until the prompt change is in

The model's appraisal prompt asks whether a message is friendly or hostile, so mood rose on "I'm heartbroken" in all 5 baseline runs. It is changed before the slice 4 flag is tested, as its own change with its own test. In the second test design, `L` is 0.147 and mood rising on a smaller share of negative-labelled turns is required to pass. The plan as a whole is approved separately, before any call.

---

## D-101: Appraisal prompt wording, flag, and model check
**Status:** RESOLVED (2026-12-03, Aniket: "Feeling and hostility", "Flag, off by default", "Yes, on the GPU computer") · **Blocking:** no

Question 1 of the appraisal prompt now has a second wording, behind `APPRAISAL_USER_FEELING_ENABLED` (off by default; off keeps the prompt byte for byte). The new wording, same JSON field:

> goal_congruence (How are things going for the user, judging by this statement? Positive: happy, relieved, sharing good news. Negative: upset, worried, sharing bad news, or hostile toward you. 0: neutral or no sign either way.)

The model check is `backend/evals/appraisal_feeling.py`: 40 hand-written messages, 3 readings each under both wordings, about 240 `gpt-6-luna` calls on the GPU computer. Its pass rule is committed before the first call and applies to the new wording, on each message's mean reading: bad news below 0 on at least 9 of 10, hostile below 0 on at least 9 of 10, good news above 0 on at least 9 of 10, neutral within 0.2 of 0 on at least 8 of 10. The old wording is reported beside it. The check covers this go-ahead only; the redesigned slice 4 test still needs its own approval (D-100).

**Result (2026-12-03):** pass on all four groups, 240 calls, none lost (`results/slice-04/appraisal-prompt/RESULTS.md`). Bad news counted 0 of 10 under the old wording and 10 of 10 under the new one. The flag stays off by default.

---

## D-102: Test the slice 4 flag without a model
**Status:** RESOLVED (2026-12-03, Aniket: "Test without model") · **Blocking:** yes, until the new plan is approved

The 3,400-call test is dropped. The flag is tested where no model appraisal runs, with no model calls: `prereg/slice-04-no-model.md`, PROPOSED. Found while writing it: the bad-news check of D-100 cannot be passed on this path, because flag-off mood never moves. The plan proposes a replacement, which needs Aniket's approval with the plan.

---

## D-103: Approve the model-free slice 4 test
**Status:** RESOLVED (2026-12-03, Aniket: "Score each message", "Run it") · **Blocking:** no

`prereg/slice-04-no-model.md` is approved as written. The bad-news rule reads the word list's score of each negative-labelled turn, and replaces the D-100 check for this test. The 40 plain messages are reported and do not decide the verdict.

**Result (2026-12-03):** pass on all three rules (0.440, 0.474, 0.248). The word list reads about a quarter of positive and negative messages. The flag stays off pending a further decision (`results/slice-04/no-model/RESULTS.md`).

---

## D-104: Keep the slice 4 flag off; check the wording on the app's default model
**Status:** RESOLVED (2026-12-03, Aniket: "Keep it off", "Yes, check it") · **Blocking:** no

`AFFECT_USER_INPUT_ENABLED` stays off and slice 4 is closed with its results recorded; no further slice 4 run without a new decision. The D-101 check is run again on `llama3.2:3b` through the app's own Ollama client on the GPU computer: same messages, same pass rule, about 240 local calls. This go-ahead covers that run only.

---

## D-105: Run the local-model wording check when the GPU computer is free, on both models
**Status:** RESOLVED (2026-12-03, Aniket: "Wait until it's free", "Both") · **Blocking:** yes for the local-model check

The GPU computer was busy with other work (94% GPU, `qwen3:4b`), and neither model needed here was installed. Nothing was started there. When Aniket says it is free: pull `llama3.2:3b` and `qwen2.5:3b`, run `evals.appraisal_feeling --provider ollama` once for each (`--model qwen2.5:3b` for the second), same messages and pass rule, about 480 local calls. `qwen2.5:3b` is what Aniket's own settings appraise with; `llama3.2:3b` is the code default. This extends D-104 to the second model.

**Result (2026-12-03):** run after Aniket said "Done, start now". Both models fail the pass rule: [local results](results/slice-04/appraisal-prompt/RESULTS.md#local-models). `qwen2.5:3b` returned the prompt's example answer on all 240 readings; `llama3.2:3b` on 151 of 240, and under the new wording it read only 3 of 10 hostile messages as negative (10 under the old). 480 calls, none retried. `APPRAISAL_USER_FEELING_ENABLED` stays off.

## D-106: Test the appraisal prompt without its example answer
**Status:** RESOLVED (2026-12-03, Aniket: "Test a fix", "New question, no example") · **Blocking:** yes for the run

D-105 found both local models copying the example JSON at the end of the appraisal prompt, and 20 further calls showed the copy is the whole reply. Candidate: the D-101 question, with everything from `Output JSON ONLY:` on replaced by "Reply with one JSON object and nothing else. Its keys are goal_congruence, norm_alignment and expectedness. Give each key your own score for this statement." It exists only in the check (`--plan no-example`); the app's prompt is unchanged.

**Run:** `llama3.2:3b` and `qwen2.5:3b`, the app's current prompt beside the candidate, 40 messages, 3 readings each, 480 calls, on the GPU computer.

**Pass rule, set before the run:** the D-101 rule applied to the candidate, each model judged on its own. A message with fewer than 3 readable replies after 3 attempts each means no verdict for that model. Passing does not change the app: that is a further decision.

**Outcome (2026-12-15, Aniket: "Retire it now"):** not completed, and retired. The 480-call run was started on 2026-12-03 and its output files stayed on the GPU computer. They were never copied to the research archive, and that machine has been offline since. No result is recorded and none is claimed: the monitor only showed that the `llama3.2:3b` job exited with code 1, which does not say whether every call was readable or whether the job crashed. D-107 replaces the generative JSON appraisal prompt with a typed encoder (#230), so the prompt route is no longer the plan. `--plan no-example` stays in `evals/appraisal_feeling.py` and its tests. If the GPU computer comes back, the files in `/data/slice4/prompt-check/` (`candidate-*.json`, `candidate-job.log`, `candidate-*.err`) can still be read and added here; that needs no new model call.

---

## D-107: Mind-on-a-Chip (Brain V4+) architectural specification locked (`#230`–`#295`)
**Status:** RESOLVED (2026-12-06, Aniket via 121-record `/grill-me` review + `gpt-6.2-sol` audits) · **Resolve by:** Phase 04 / Mind-on-a-Chip backlog · **Blocking:** no

Aniket locked a 117-decision target specification (from 121 verbatim interview Q&As plus explicit directives) extending Brain V4 into a sealed-appliance **Mind-on-a-Chip** architecture, codified across 33 parent GitHub issues (`#230`–`#262`) and 33 linked verbatim decision sub-issues (`#263`–`#295`):

1. **Unified Offline / Private Compute Fabric (`#234`, `#243`, `#249`, `#250`):**
   - **Offline and Private Server are one unified private compute fabric** (`Sealed 32–64 GB 3nm/2nm SoC >= 250 GB/s` + connected user GPU box over LAN/direct link), operating identically with or without public internet (`WAN`). Base Apple M6 (`170 GB/s`) is excluded; reference SKUs are **64 GB Mac mini M5 Pro** (`307 GB/s`), **Jetson Thor T4000** (`64 GB`, `273 GB/s` Linux CUDA), and user LAN CUDA boxes (`home-gpu` / `DGX Spark 128 GB`).
   - Host-native cognitive monolith + consolidated **Postgres 18 / `pgvector 0.8`** (`halfvec(768)`) on dedicated local NVMe SSD, retiring Docker VM overhead and Neo4j/Qdrant after corpus parity checks (`#235`) and **removing `ALLOW_SQLITE_FALLBACK` completely** (`#253`).
2. **Birth SLM, Cross-Platform `DoRA` & Role Split (`#230`, `#236`, `#250`, `#251`):**
   - Preserves `D-026` (one birth-pinned model for life): monolingual base for single-language personas, multilingual base for multi-language/code-switching personas; `profile.py` script checks parameterized by manifest `language` (`#232`).
   - Immutable **`Q4_K_M` GGUF** baseline (`Qwen/Qwen3.5-9B` Apache 2.0 dense; `Qwen3-30B-A3B-Instruct-2507` Apache 2.0 MoE; rejecting `LFM2.5-24B-A2B` due to its `$10M` commercial revenue cap). `MLX-LM` (macOS) / `PEFT` (CUDA) overnight `DoRA` exports runtime adapters (`export-lora`/runtime adapter) without repeatedly re-quantizing `Q4`. `8K` wake context escalating to `32K`; mandatory execution manifest & Role Commit Receipts.
   - Replaces failing 3B JSON appraisal prompts (`D-105`) with **`jhu-clsp/mmBERT-small` (`140M`)** on NPU (`ModernBERT-base` English control), predicting 4 separate calibrated heads (`user_situation_valence`, `directed_hostility`, `agent_goal_impact`, `uncertainty`) trained on public + curated edge cases (zero `R-14` frontier-output risk), with enumerated `64/128/256` shapes (`FP16 -> W8A8`), locale-calibrated abstention, and clause-buffered semantic egress validation.
   - Track T5 (`124M–200M` from-scratch model, `D-034`) remains an independent long-term R&D track.
3. **Memory, Multi-Person Parity & Continuity (`#231`, `#233`, `#237`, `#238`, `#252`, `#253`, `#254`, `#258`, `#261`):**
   - **Supersedes `DR-003` (single-relationship lock):** Full multi-person social parity across recurring household/team members via local speaker (`WeSpeaker SimAMResNet34` + `ASVspoof 5`) + face embeddings tagging `person_id`, Postgres RLS (`app.person_id`) visibility ACLs, and `ephemeral_guest` exclusion from Sleep `DoRA`.
   - True bitemporal (`valid_at` + `known_at`) `TemporalMemoryStore`, `dispute_group_id` resolution, typed predicate cardinality, assertion dependency DAG, `event_id` dedup, foreground-utility-only reinforcement, Ledoit-Wolf SubQ cluster covariance shrinkage, and `LongMemEval`/`MemoryAgentBench` comparator vs. `Graphiti`/`Letta`/`Mem0`.
   - **Extends `DR-033` to memory continuity:** No selective user "forget/erase" button during live life for enrolled consenting members (disclosed upfront in Terms of Service; whole-device wipe remains under user physical custody), reconciled with `D-059` exclusion/redaction for unconsented third parties and bystanders (`#258`).
   - Global PAD mood carries naturally across household interactions while trust, ToM (`exposed`/`asserted`/`understood`), and goal rewards remain `person_id`-bound; dedicated distress detection runs independently of agent mood.
4. **Sovereign Perception, `24 fps` Gate, & Agentic Tools (`#234`, `#242`, `#244`, `#245`, `#246`, `#256`, `#257`, `#260`):**
   - Unified primary perception/synthesis across the offline/private fabric: **`Qwen3-TTS-12Hz-0.6B/1.7B`** + **`VoxCPM2`**, **`Nemotron 3.5 ASR 0.6B`** + **`Qwen3-ASR`** + **`SenseVoiceSmall`**, **`Qwen3-VL-4B-Instruct`**, and **`LS-EEND`** + **`Nemotron 3 Diarization`** / **`pyannote Community-1`** (with `Kokoro-82M`/`Pocket TTS`, `Moonshine`/`Parakeet EOU`, `FastVLM-0.5B` only if physically detached from the private GPU node).
   - **`24 fps` native-RAM perceptual gate** (zero persisted raw JPEGs), volatile pre-trigger ring, hardware-driven privacy-mute LED, dual-layer `VoiceProcessingIO`/`PipeWire`/`AEC3` echo cancellation, reversible speculative ducking, 4-state heard history, canonical text-to-PCM spans, and finish-buffered-clause graceful suppression on guest entry.
   - Full agentic tools (`calendar`, `messaging`, `smart home`, `scripts`) via per-turn composed **GBNF** decoding, **`Wasmtime/WASI`** + App Sandbox/XPC / Bubblewrap sandboxing, 3-tier `person_id` authorization, 1-use arg/version-bound confirmation grants, pinned MCP + **`CaMeL`** field provenance, `UNKNOWN` timeouts + idempotency, `UNSUPPORTED` non-simulated connectors, and actuator interlocks.
5. **Sleep Plasticity, Custody, OTA & Graduation (`#239`, `#240`, `#241`, `#247`, `#248`, `#255`, `#259`, `#262`):**
   - **Build order:** Close Brain V4 live loops first (`Phase A`), then enable overnight rolling `DoRA` (`rank 16–32`, explicit `DoRA_TARGET_MAP` excluding `SwitchLinear`, PII-scrubbed person-capped drama-stratified replay, anti-sycophancy filter, `<500 ms` AC/thermal GPU-fenced preemption, `OfflineAdapterGate` byte-SHA binding + `min_pass_rate > 0` + KV drain + Day-0 origin anchor + `N`-failure circuit breaker).
   - User-held Shamir/hardware master key custody + Secure Enclave sub-keys, encrypted watermarked backup/restore with anti-fork lineage leases (`D-027`, `D-029`), Open-Core MIT kernel split (`D-037`), TUF signed A/B OTA rollback (`D-020` conformance gate), and **Phase B graduation bar**: `2x2` (`DoRA x SpeechIntent`) blind audio/video evaluation reaching `>= 70%` clustered lower-bound preference over both bare SLM (`D-021`) and frozen Brain V4 (`D-031`).

---

## D-108: Remove `Links` CI workflow (`.github/workflows/links.yml`)
**Status:** RESOLVED (2026-12-06, Aniket: "remove the link checker ci from th repo, and then push") · **Blocking:** no

Deleted `.github/workflows/links.yml` and its dedicated workflow-parsing test `backend/tests/test_links_workflow.py`. `.lycheeignore` is retained because `.pre-commit-config.yaml` still passes `--ignore-words=.lycheeignore` to `codespell`.

---

## D-109: Tooling, Packaging, Migration, Tracing & Wave 1 Audit (`#297`–`#306`)
**Status:** RESOLVED (2026-12-07, Aniket via `/grill-me`, all recommended options taken) · **Resolve by:** Wave 1 backlog · **Blocking:** no

Aniket resolved 12 architecture/tooling decisions across the Wave 1 technology audit, resulting in issues `#297`–`#306` plus addendum comments on `#296`, `#226`, and `#253`:

1. **Python packaging (`#299`):** Adopt `uv` with a committed `uv.lock` now across local, CI, and Docker builds.
2. **Schema migrations (`#297`):** Adopt `dbmate` (plain versioned SQL, MIT, no Python runtime dependency) since closed `#158` (Alembic) is absent from the tree.
3. **On-device OpenTelemetry (`#298`):** Propagate trace IDs via NATS headers (alongside `X-Latency-Meta`) and add `ModelRole` spans with local-only OTLP export (no WAN egress per `#243`), replacing missing closed `#159`.
4. **Real Postgres CI gate (`#300`):** Keep `MockAsyncPG` in `conftest.py` for fast unit gates, and add a Postgres CI service container + `real_pg` pytest marker (`pg16` then `pg18`) covering schema apply, embedding provenance, RLS (`#258`), and bitemporal queries (`#252`).
5. **Eval analytics engine:** Use DuckDB over Parquet for Slice 10 lifesim sweeps and bootstrap CIs only, keeping JSON run files authoritative via a deterministic tested JSON-to-Parquet exporter.
6. **Lexical search licensing (`#253`):** Reject AGPL ParadeDB `pg_search` in any shipped kernel path to keep the MIT open-core split (`D-037`, `#240`) clean; use Postgres FTS+RRF first and treat AGPL tools as benchmark-only.
7. **Frontend hygiene (`#304`):** Remove unused `@prisma/client`, `prisma`, and stale `pnpm-lock.yaml` now; enforce TypeScript and tests when `#245` builds the new console.
8. **Python audio hop (`transport_agent.py`):** Measure end-to-end audio hop latency with OpenTelemetry spans (`#298`) and WebRTC receiver probes (`#227`) before committing to a Rust LiveKit SDK port.
9. **Model checking (`#252`, `#254`, `#225`):** Add `Hypothesis` `RuleBasedStateMachine` tests for bitemporal assertions (`#252`) and CAS revision fencing (`#254`) first, followed by `proptest` + `loom` for Rust wire fences; keep `mutmut` warn-only.
10. **`ClaudeCodeClient` failure contract (`#301`):** Raise typed exceptions (`ModelUnavailable`, `ModelTimeout`), kill child processes on `CancelledError` / `GeneratorExit` in `finally`, and test each failure path rather than returning error text as replies.
11. **`backend/scripts/reset_persona.py`:** Retain strictly as a developer-only tool that refuses to execute unless the target directory carries an offline-copy marker (`OFFLINE_MARKER`), documented with tests against `DR-033` and `D-025`.
12. **Deferred/other filed items:** File all Wave 1 findings (`#302` `expression.py` `cognitive_rust` fallback, `#303` Compose no-op healthchecks, `#305` ledger drift, `#306` phasic cortisol persistence) and fold addenda into `#296` (47 `json.loads` call sites), `#226`, and `#253`.

---

## D-110: Deep Five-Agent Technical Re-Audit & Wave 2 Architecture Decisions (`#307`–`#316`)
**Status:** RESOLVED (2026-12-08, Aniket via `/grill-me`, 11 recommended options taken; informed by 4 `research` auditors + `codex exec -m gpt-6-luna`) · **Resolve by:** Wave 2 backlog · **Blocking:** no

Aniket resolved 11 cross-system architecture, security, performance, and quality decisions completing the full-repo technology audit, resulting in cohesive deduplicated issues `#307`–`#316`:

1. **Voice expression contract (`#312`):** Converge strictly on `SpeechExpressionWire` as the sole voice contract: strip/ban inline `<pause=...>`/`<hesitate>`/`<breath_fast>` tags in `action.py`/`identity.py`, make `contracts::ChatOutput.metadata` nullable (`Option<JsonMap>` / empty map default), honor `expression.trajectory` + boundary-only hesitations in `voice-agent`, and expire/retire shadowing `agent.voice.modulation`.
2. **NATS Core vs JetStream boundary (`#313`):** Move high-rate ephemeral telemetry/media (`audio.inbound`, `user.voice.properties`, `audio.playback.visemes`, `PLAYING` lifecycle ticks, `ambient.noise.telemetry`) to Core NATS (`nc.publish/subscribe`) and use ephemeral consumers for live media/stop (`deliver_policy="new"` bugs); upgrade `voice-agent` `chat.output` to JetStream with `$JS` grants.
3. **Auth & reverse-proxy posture (`#307`, `#309`):** Proxy browser HTTP traffic through Next.js BFF Route Handlers so `BACKEND_ACCESS_KEY` stays server-side, remove unconditional `is_loopback_client` auth bypass (`main.py:143`) unless explicitly flagged, drop `?key=` on HTTP endpoints, and fix `/vision/toggle` auth.
4. **Browser voice cloning sample rate (`#307`):** Fix both sides: migrate `useVoiceRecorder.js` to `AudioWorkletNode` + `OfflineAudioContext` `22050 Hz` resampling + unmount cleanup, AND allow `backend/app/api/voice.py` to downsample valid higher-rate (`>= 22050 Hz`) mono WAV uploads cleanly.
5. **Async event-loop blocking & SQLite hygiene (`#308`, `#309`):** Move `main.py:52` `ensure_models_provisioned()` onto async `httpx` (dropping `requests`), run export/import tar & SQLite operations via `asyncio.to_thread`, migrate `WorkingMemoryStore` to `redis.asyncio`, route Tier-1 SQLite calls through an async-pooled helper with enforced `.close()`, and fix `SQLitePool.close()` no-op.
6. **Subconscious identity & dead review queue (`#309`, `D-025`):** Retire the dead in-memory `LearningReviewQueue` and wire `SubconsciousAgent` `ReflectionService` to the shared Postgres-hydrated `IdentityManager` + corroborated auto-commit `LearningGovernor` (`D-025`/`D-038`).
7. **Hot-path Python CPU & PyO3 (`#315`, `#316`):** Immediately fix `O(N^2)` accumulated-buffer streaming validation in `action.py`, swap uncached `jsonschema.validate()` for compiled `jsonschema-rs`, reuse in-memory numpy frames across `VisionAgent` (3x JPEG decode removal + `opencv-python-headless`), and release GIL via `py.detach()` + array inputs in `cognitive-rust` `score_memories_actr_sqlite` with pure-Python fallbacks (`memory_store.py:2354`, `surfacing_agent.py:18`); benchmark Rust `aho-corasick`/`RegexSet` with Unicode parity checks before porting D-074 `value_screen` filters.
8. **Rust CI & supply-chain gates (`#315`):** Fix Linux `$ORIGIN` rpath in `stt-agent/build.rs` so `.github/workflows/ci.yml:139` drops `continue-on-error: true`; enforce `cargo fmt --check`, `clippy` (`-D clippy::await_holding_lock -D clippy::unwrap_used`), `cargo-deny`/`cargo-audit`, and Cargo caching; scope `cargo-mutants` + `criterion` to `contracts` and audio/`ReverbFilter`.
9. **Voice-agent DSP & LiveKit bridge networking (`#314`):** Replace hand-rolled `extract_wav_data` with `hound`, fuse voice DSP into a single-pass `f32` scratch buffer, remove `.unwrap()` / div-by-zero / blocking `fs::read` / turn-switch state leaks, and fix `livekit.yaml:9` container-to-container bridge addressing (`node_ip: 127.0.0.1`).
10. **Storage wing integrity, Docker bloat & eval math (`#308`, `#310`, `#311`):** Add `memories(wing)`, `(wing, room)`, `UNIQUE(content, wing)`, `messages(session_id)`, and `archived_memories` indexes in `dbmate` (`#297`), filter `_refresh_memories` by `wing`, wrap `apply_actr_decay` in a Postgres transaction outside Qdrant I/O, remove `runtime_bootstrap.py` DDL drift, and register `pgvector.asyncpg` binary codecs (`psycopg3` deferred until profiling); exclude 7.4 GB `target/` and `*.db` in `backend/.dockerignore`, drop `root` in `Dockerfile.sovits`, fix `pip-audit` + `release.yml` SBOM; switch `BrainBench` abstention to calibrated `relevance`, raise cluster seed count / address Holm-Bonferroni small-`M` floor, fix `lifesim` supersession indexing, and fix `tools/repo_intel` edge/newline bugs while keeping AST/lexical indexing until a fixture corpus justifies `tree-sitter`/`SCIP`.

---

## D-111: Build slice 7 as the approved plan, model-free, source turn in `provenance`
**Status:** RESOLVED (2026-12-15, Aniket: "Approved slice 7 plan, model-free", "Provenance string") · **Blocking:** no

Issue #231 asks for more than `prereg/slice-07.md` (bitemporal times, per-person audience slots). Aniket chose the approved plan (floors approved in D-065) and left the rest of #231 to follow #233, #235 and #252. The source turn rides in the `provenance` string, as the plan proposed and D-059 decided; there is no schema change. Built: the deterministic half of the writer behind `BELIEF_WRITER_ENABLED` (default off), with the extractor injected and none shipped. Result and the six places this build chose where the plan left an item open: [results/slice-07/README.md](results/slice-07/README.md). No model call was made. The extractor, its eval and every measured floor still need a separate go-ahead.

---

## D-112: Slice 8 step 1 is a current-facts block, not a snippet filter
**Status:** RESOLVED (2026-12-15, Aniket: "Slice 8 read path first", "Current-facts block first") · **Blocking:** no

Retrieved snippets carry no link to beliefs, so enforcing supersession at read could be built two ways. Aniket chose the block: behind `MEMORY_TEMPORAL_TRUTH_ENABLED` (the flag the `+temporal` arm already named), read the user's facts from the temporal store at an explicit time, put them in the chat prompt as the authority on present-tense facts, answer past-tense questions from the rows that held then, and label (not drop) snippets that name a replaced value. Filtering snippets through beliefs waits until memories record their source turn. Built and described in [results/slice-08/README.md](results/slice-08/README.md). No model call, nothing measured, and no slice 8 preregistration exists yet; the plan's measure (paired current and historical questions, `obsolete_win`, three arms) needs the slice 7 extractor and a separate go-ahead.

---

## D-113: Slice 7 extractor and eval are built model-free; the first model call waits for a go-ahead
**Status:** RESOLVED (2026-12-15, Aniket: "Extractor and eval, no calls yet") · **Blocking:** the 20-turn timing run and everything after it

Built `LLMBeliefExtractor` (variants A and B), the lifesim gold counter, an oracle replay through the real writer, and the eval harness with controls, tested with fake models only. The plan's panel counts reproduce only when person status, person relation and belief stance are added, so floors use the writer's own 415 assertions and 107 pairs. Details, control results and the call projection (10,851 worst case, under 14,400) are in [results/slice-07/README.md](results/slice-07/README.md). The harness has no command that reaches a real model. The next step is the 20-turn timing run, which needs Aniket's go-ahead (D-075); the GPU computer came back online 2026-12-15 but nothing was started on it.

---

## D-114: Slice 7 model runs move to a Colab L4; timing on `qwen2.5:14b` and `qwen2.5:3b`
**Status:** RESOLVED (2026-12-18, Aniket, question dialog: "L4, 24 GB", "qwen2.5:14b, qwen2.5:3b", "Stop both, then L4") · **Blocking:** the tune tournament, until the timing is read

The home GPU computer was busy or unreachable after the 2026-12-15 go-ahead, so the slice 7 runs use a Colab L4 session (compute units from Aniket's Pro plan). The data is the synthetic lifesim panel and the public repository only. First run: the 20-turn timing check, variant A, once per model, nothing scored against gold. `qwen2.5:3b` is what the deployment `.env` uses elsewhere; `qwen2.5:14b` asks whether a stronger model clears the floors. The session is stopped when the work ends. This does not approve the tournament or a floor run.

## D-115: Variant B on the 200-turn sample, with the verifier as written and with a lasting-fact check
**Status:** RESOLVED (2026-12-18, Aniket, question dialog: "B, both checks") · **Blocking:** the tune tournament, until over-extraction is under control

A prompt rule did not stop `qwen2.5:14b` writing facts from turns that state none (D-114 sample). Same 200 tune turns, one Colab L4 session: the single call, variant B as preregistered, and variant B with the verifier also asked for a lasting fact. Extraction replies are shared across the three, so only the check differs. The lasting-fact wording was written after reading this sample's errors, so a gain here must be confirmed on turns it was not written from. No floor is decided and the tournament is not approved.

**Stopped (2026-12-18, Aniket: "stop the colab work").** The job was stopped during its first arm, so there is no result for any arm. Under half a compute unit was used. The session is terminated. Running it again needs a new go-ahead.
