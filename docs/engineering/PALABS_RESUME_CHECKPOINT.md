# PALabs reconciliation checkpoint

Status: **awaiting Aniket's review**, 2026-11-30. The workspace reconciliation
and resume plan are ready for review. This checkpoint does not authorize
resuming the Brain V4 roadmap. The product checkout was at `0585018d` when this
reconciliation began; use Git for the current head after the reconciliation
commit is pushed.

## Owner direction

Aniket asked to inspect the entire PALabs workspace and its Claude conversation
history, reconcile the records, work directly on `main`, push the changes, and
stop for his review before resuming planned work. No third-party API key is
needed for now. This does not remove or enable the optional Anthropic provider.
Do not start model-backed experiments or use the home GPU until Aniket gives a
new go-ahead. Brain V3 stays frozen under D-010. Preserve the existing local
data and worktrees.

## Workspace boundaries and preservation

`~/Projects/PALabs` is a workspace container, not one Git repository. It holds
five checkouts: `AI_friend`, `benchmarks`, `brain-research`, `partnerships`, and
`website`; local non-Git data includes `AI_friend-research-data/`, the historical
`brain-v4/` archive, and `prompt.md`. The root `AGENTS.md`, `CLAUDE.md`, and
`GEMINI.md` symlink to `AI_friend/CLAUDE.md`. After fetching all five remotes on
2026-11-30, each local `main` matched `origin/main`; the reconciliation changes
are in `AI_friend`, and the benchmark correction is already pushed in
`benchmarks` at `b4f02ed`.

The product repository has 12 linked worktrees including its `main` checkout.
All 11 non-main worktrees contain changes or local environment files. They were
left untouched:

| Worktree path | Branch | Dirty paths | Note |
|---|---|---:|---|
| `~/.claude-worktrees/AI_friend-2527627756/codex-lsv` | `codex/brain-v3-lsv` | 12 | V3 expressed-valence work |
| `~/.claude-worktrees/AI_friend-2527627756/codex-w1a` | `codex/brain-v3-w1a` | 24 | V3 W1 build |
| `~/.claude-worktrees/AI_friend-2527627756/codex-w1b` | `codex/brain-v3-w1b` | 18 | V3 W1 build |
| `~/.claude-worktrees/AI_friend-2527627756/codex-w2` | `codex/brain-v3-w2` | 41 | V3 W2 build |
| `~/.claude-worktrees/AI_friend-2527627756/codex-w3a` | `codex/brain-v3-w3a` | 20 | V3 W3 build |
| `~/.claude-worktrees/AI_friend-2527627756/codex-w3b` | `codex/brain-v3-w3b` | 30 | V3 W3 build |
| `~/.claude-worktrees/AI_friend-2527627756/codex-w5` | `codex/brain-v3-w5` | 10 | V3 W5 build |
| `~/.claude-worktrees/AI_friend-2527627756/codex-w5b` | `codex/brain-v3-w5b` | 1 | V3 W5 build |
| `~/.claude-worktrees/AI_friend-2527627756/ff53b3e9` | `Aniket-a14/brain-runtime-audit-ff53b3e9` | 1 | local `.venv` |
| `AI_friend/.claude/worktrees/agent-ac06f9551a5b0bcd9` | `claude/lifesim-text-b` | 1 | untracked `backend/.venv` |
| `AI_friend/.claude/worktrees/agent-adab96b2975adf663` | `worktree-agent-adab96b2975adf663` | 5 | untracked slice-4 baseline, seed preregistration and smoke results |

The private Claude logs and external worktrees are not copied into tracked
files. The local workspace inventory is metadata-only; its documented scope
does not include external worktrees, Claude conversation logs, ignored file
contents, or semantic review.

## Claude conversation history

The local Claude project directory contains 49 JSONL records: two top-level
conversations and 47 nested subagent conversations, spanning 2026-09-24 through
2026-11-04. The raw transcripts and detailed indexes remain local. Repeated
resumed context and subagent handbacks are not separate owner decisions. The
crosswalk links durable choices to `DECISION_LOG.md`, `PROJECT_STATE.md`, and
the slice records instead of copying transcript content.

The September work covered parts of V3; the full W1 model-backed memory run and
W3 trust tournament were incomplete at the recorded stop. The October work
shifted to architecture, V4 implementation and repo-intel. The November
Graphify conversation concerned index access and coverage; an indexed snapshot
is not proof of current checkout freshness or exhaustive documentation/data
coverage.

## Current product and roadmap status

Use [PROJECT_STATE.md](../brain-v4/PROJECT_STATE.md) as the V4 status ledger,
[DECISION_LOG.md](../brain-v4/DECISION_LOG.md) for owner choices, the
[slice matrix](../brain-v4/SLICE_STATUS.md) for per-slice evidence, and the
[decision crosswalk](PALABS_DECISION_CROSSWALK.md) for navigation. The
2026-10-28 [roadmap checkpoint](ROADMAP_CHECKPOINT.md) is a historical snapshot;
its F1/F2 and Wave A resume steps are not current instructions.

- The approved V4 plan is slices 0–15, with 2 split into 2a/2b and later 4b
  and 10a additions. Work is recorded through 4b and 10a; implementation is
  not complete.
- Slice 4's model-backed baseline was not run. D-050/D-054/D-055 contain the
  approved design and counted retry rules; the recorded pause requires
  Aniket's go before resuming it.
- Slice 4b's model measure is unrun and the final code fixes were not reviewed
  after two critic rounds. Slice 5's round 2 failed; its fixes were not
  re-reviewed, and its model-backed measure is unrun. Slice 10a's final fixes
  were not re-reviewed; tuning on three held-out misses contaminated the
  post-fix 40/40, so a fresh held-out set is needed.
- Slice 9 still needs the second rater and adjudicator named. Slice 2b and 3
  depend on GPU/model gates; no local GPU availability claim was refreshed.
- D-042 directs bi-temporal wiring inside slices 4 and 5, while the later slice
  plan and D-059 place the belief writer/read enforcement in slices 7 and 8.
  Current static inspection finds the store constructed and injected, with no
  direct belief-writing or contradiction call outside the store. Dynamic paths
  have not been ruled out. Do not silently choose an interpretation; resolve
  the record before choosing the implementation sequence.
- F1 in the October checkpoint was fixed in `2569ae0a`. F2 was still present on
  2026-11-30. It was fixed on 2026-12-01 with the other CI failures (a second
  D-rated function, `value_screen._scan`, the slice 10a README wording and the
  V6 timing limit, D-074). This did not resume the roadmap. The changed files
  need fresh repo-intel receipts at resume step 3.

## Repository intelligence status

Repo-intel applies to the declared `AI_friend` scope, not all five checkouts or
the local archives. At the final reconciliation refresh, snapshot 107 parsed
and indexed all 1,001 in-scope files; after this checkpoint's receipt, all 1,001
are read and reviewed at their current hashes, with zero inventory failures or
files changed since analysis. The non-strict completion gate is open. The
separate whole-file second-reader count is 0, so this does not mean each file
was independently verified. The claims ledger has 41 `verified`, 16
`supported`, and 10 `superseded` claims, with no stale or disputed claims;
claim checks and whole-file reviews are different evidence.

The workspace inventory has a separate local JSON output and records checkout
HEAD, branch and dirty state, listed file hashes and explicit exclusions. It is
not a security scanner or semantic audit. `AI_friend-research-data/MANIFEST.tsv`
lists 178 files whose size and SHA-256 were checked locally on 2026-11-29. A
separate local `ADDITIONAL_MANIFEST.tsv` records the 50 files outside that
original manifest (48 under `codex-drafts/`, plus `README.md` and `INDEX.md`).
These hashes record present bytes; they do not prove historical archive
completeness.

## Resume sequence after Aniket's review

1. Wait for Aniket's explicit approval. The current project status is
   `awaiting-decision`; the older `in-progress` rows in the history do not
   override this owner gate.
2. Read this checkpoint, `PROJECT_STATE.md`, `DECISION_LOG.md`, the slice
   matrix, and `docs/engineering/repo-intel/USAGE.md`. Check current Git and
   worktree state; preserve the 11 dirty non-main worktrees above.
3. Refresh deterministic grounding in `AI_friend`: run repo-intel `resume`,
   `reconcile`, `inventory`, `index`, and `claims recheck`; run current
   `status`/`gate` before acting. Its SQLite index is local and ignored.
4. Reconcile D-042 against current source and tests, then record any owner
   decision before changing the slice sequence.
5. If Aniket approves the V4 run, the previously queued slice-4 baseline is the
   next recorded model-backed measurement. Recheck its preregistration, reset
   conditions and the specific owner go first. Do not start GPU or model work
   just because this checkpoint exists.

No cleanup, branch deletion, worktree removal, archive rewrite, V3 unfreeze or
roadmap implementation was performed as part of this reconciliation.
