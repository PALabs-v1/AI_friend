# Local workspace inventory

Run from AI_friend with Python 3.11 or later:

```sh
python3 -m tools.workspace_inventory .. --out /private/tmp/palabs-workspace-inventory.json
```

The JSON records entries beneath five named Git checkouts, the two local
archive directories, and `prompt.md`. Git's cached path list supplies a tracked
flag for entries inside each checkout. Git ignored and untracked files are
listed but not hashed. Selected tracked text and selected archive text are
hashed with SHA-256 in chunks. No file contents are emitted. Symlinks are
listed without following them. Names indicating credentials, environment
files, databases, private directories, caches, models, dependencies and build
output are excluded before hashing; excluded directories are recorded as one
entry rather than enumerated. Binary or unrecognized formats are excluded.
Errors are recorded and produce exit code 1. The output file is mode 0600 and
can contain private paths; keep it local and do not commit it.

This is a metadata snapshot, not semantic review or a security scanner. The
filename denylist cannot recognize every secret, and selected text files can
contain confidential data. Archive files are not covered by Git ignore rules;
review the archive's scope before scanning. It does not calculate Git dirty
status, recurse through Git submodules as independent repositories, inventory
Claude conversation logs, or establish backup completeness. Concurrent edits
can change a file during a scan, including replacing a file with a symlink
between inspection and opening it. Run against a trusted, stable workspace;
re-run after changes and compare snapshots. An existing output is overwritten:
choose a dedicated path outside the scanned roots.
