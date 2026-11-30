# PALabs workspace map

Snapshot: 2026-11-30. This map describes the local workspace at
`~/Projects/PALabs`, not a single Git repository. The five checkouts below
are independently versioned. After fetching all five `origin` remotes and
pushing the reconciliation, their local `main` checkouts matched `origin/main`.
The benchmark correction is at `b4f02ed` in `benchmarks`.

## Entry points and boundaries

| Workspace path | Role | Start here |
|---|---|---|
| `AI_friend/` | Product: backend, frontend, contracts, runtime, tests, eval harness and current engineering records. | [Product README](../../README.md), [architecture](../../ARCHITECTURE.md), [V4 project state](../brain-v4/PROJECT_STATE.md), [decisions](../brain-v4/DECISION_LOG.md) |
| `benchmarks/` | Separated benchmark reports, datasets, research scripts, notebooks and evidence; earlier measurements describe their named revisions. | `benchmarks/README.md`, `benchmarks/PROVENANCE.md` |
| `brain-research/` | Preserved V2 and frozen V3 research documents with filtered Git history. | `brain-research/README.md`, `brain-research/PROVENANCE.md` |
| `partnerships/` | Private outreach, partnership and IP materials. Technical claims require checking before external use. | `partnerships/README.md` |
| `website/` | Separately versioned Next.js website, docs and demos. | `website/README.md` |
| `AI_friend-research-data/` | Local, non-Git archive of reports, results and archived drafts. | `AI_friend-research-data/README.md`, `INDEX.md`, `MANIFEST.tsv` |
| `brain-v4/` | Local historical V4 base archive, not the live V4 ledger. | `brain-v4/README.md`; use [D-011](../brain-v4/DECISION_LOG.md) for its current status |
| `prompt.md` | Local repository-intelligence directive and its acceptance gates. | `prompt.md`; [reconciliation checkpoint](PALABS_RESUME_CHECKPOINT.md) records the current review gate; [roadmap checkpoint](ROADMAP_CHECKPOINT.md) records the earlier interruption |

Workspace paths in the table are relative to `~/Projects/PALabs`; the links
within this document point into the product repository. The root `AGENTS.md`,
`CLAUDE.md` and `GEMINI.md` symlink to `AI_friend/CLAUDE.md`. The root `.claude/`
was empty at this snapshot; Claude session records are kept outside the
workspace under the user's Claude project directory. Treat those records as
private historical evidence, not as an automatically current project ledger.

The workspace contains five Git checkouts. D-037 also mentions `.github` in
the organization layout; no separate `.github` repository is present at this
workspace root. `.github/` directories inside a checkout are part of that
checkout, not additional repositories.

At this snapshot the product repo has 12 linked worktrees including the main
checkout. Its 11 non-main worktrees contain uncommitted changes or local
environment files and are preserved; their branches and dirty-path counts are
listed in the [resume checkpoint](PALABS_RESUME_CHECKPOINT.md). The local
workspace inventory deliberately excludes external worktrees and records the
in-repository `.claude/worktrees` directories as excluded.

## Sources of truth and the pending cutover

Runtime claims must be checked against the applicable code revision. For V4,
the decision log records owner choices and `docs/brain-v4/PROJECT_STATE.md`
is the working status ledger; compare its dated progress entries and results
with the [slice matrix](../brain-v4/SLICE_STATUS.md) for detail and uncertainty.
The [decision crosswalk](PALABS_DECISION_CROSSWALK.md) links standing
directions to their records. The engineering context ledger is historical where
later decisions or current code supersede it.

[D-037](../brain-v4/DECISION_LOG.md) records the split as **copy now, delete
later**. The V2/V3 copies in `brain-research/` retain provenance; product-side
paths and checks still refer to the copies in `AI_friend/`. V3 is frozen by
D-010. D-037 schedules removal and pointer/checker updates for a later cutover
after V3 is unfrozen by Aniket. Live V4 records stay in
`AI_friend/docs/brain-v4/` until that cutover. D-011 retains the root
`brain-v4/` archive until Aniket directs its removal. Do not infer permission
to delete either copy from the existence of the split repositories.

The executable BrainBench harness remains in
`AI_friend/backend/evals/brainbench/`, where it imports the product brain.
The `benchmarks/` checkout holds the separated benchmark material; large run
data stays in the local research archive under D-037. Some separated scripts
still expect the product checkout's paths, as their README explains. The
partnership repository is private; do not copy its contents into public
repositories. Repository visibility and licenses were not checked live.

## Research archive scope

On 2026-11-29, a local comparison before the supplemental manifest was added
found 228 files excluding `MANIFEST.tsv`.
All 178 manifest entries existed and matched their recorded size and SHA-256;
50 additional files were outside the manifest: 48 under `codex-drafts/`, plus
`README.md` and `INDEX.md`. The manifest itself is a separate metadata file.
The extras were counted but were not covered by that hash comparison. The
generated index dates from 2026-09-26 and cannot be treated as a complete
inventory of later additions. The draft archive guide identifies those drafts
as provenance before review; do not restore them over reviewed code.

The separate local `ADDITIONAL_MANIFEST.tsv` inventories the 50 extra files
with size and SHA-256. The original generated manifest remains unchanged. The
supplemental manifest is local and is not part of the 228-file count above. Do
not silently treat either manifest as proof that the archive has an
independent expected inventory.

## Working across boundaries

1. Start with [repo-intel usage](repo-intel/USAGE.md) for the product checkout;
   its coverage applies to its declared scope, not all five repositories.
2. Follow a claim to its source revision, original result and decision before
   copying a number or assertion to another repository or the website.
3. Preserve frozen documents and private material; use explicit links and
   dated status notes to distinguish a live record from a historical copy.
4. Update the appropriate repository's own entry point and this map when a
   boundary changes; record the authorizing decision for a cutover.
