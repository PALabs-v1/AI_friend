# PALabs workspace map

Snapshot: 2026-11-29. This map describes the local workspace at
`~/Projects/PALabs`, not a single Git repository. The five checkouts below
are independently versioned; check their current branch, working tree and
upstream before changing or relying on them. Their local `main` checkouts were
clean when this map was written. Remote freshness was not checked.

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
| `prompt.md` | Local repository-intelligence directive and its acceptance gates. | `prompt.md`; [roadmap checkpoint](ROADMAP_CHECKPOINT.md) records the earlier interruption |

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

## Sources of truth and the pending cutover

Runtime claims must be checked against the applicable code revision. For V4,
the decision log records owner choices and `docs/brain-v4/PROJECT_STATE.md`
is the working status ledger; compare its dated progress entries and results
with its header until the status is reconciled. The engineering context ledger
is historical where later decisions or current code supersede it.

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

On 2026-11-29, a local comparison found 228 files excluding `MANIFEST.tsv`.
All 178 manifest entries existed and matched their recorded size and SHA-256;
50 additional files were outside the manifest: 48 under `codex-drafts/`, plus
`README.md` and `INDEX.md`. The manifest itself is a separate metadata file.
The extras were counted but were not covered by that hash comparison. The
generated index dates from 2026-09-26 and cannot be treated as a complete
inventory of later additions. The draft archive guide identifies those drafts
as provenance before review; do not restore them over reviewed code.

The separate local `ADDITIONAL_MANIFEST.tsv` now inventories the 50 extra
files with size and SHA-256. The original generated manifest remains unchanged. Do not silently treat the existing manifest as proof
that every file in the archive has been verified.

## Working across boundaries

1. Start with [repo-intel usage](repo-intel/USAGE.md) for the product checkout;
   its coverage applies to its declared scope, not all five repositories.
2. Follow a claim to its source revision, original result and decision before
   copying a number or assertion to another repository or the website.
3. Preserve frozen documents and private material; use explicit links and
   dated status notes to distinguish a live record from a historical copy.
4. Update the appropriate repository's own entry point and this map when a
   boundary changes; record the authorizing decision for a cutover.
