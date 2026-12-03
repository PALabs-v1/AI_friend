# Slice 4 baseline harness: how to run it, and its limits

Fixed 2026-12-01 against [`REVIEW.md`](REVIEW.md) and D-077 to D-079. The design and pass rule are in [`prereg/slice-04.md`](../../../prereg/slice-04.md) and [`prereg/slice-04-seeds.md`](../../../prereg/slice-04-seeds.md).

**A real smoke test ran on 2026-12-01** ([results](#real-smoke-test-2026-12-01)). The full baseline on `gpt-6-luna` was approved on 2026-12-01 (D-090) and finished on 2026-12-03, 50 of 50 runs: see [`RESULTS.md`](RESULTS.md).

## Before a real run

1. Commit your changes. The harness refuses uncommitted code under `backend/app`, `backend/evals` or `backend/crates`.
2. Pick a data folder with `--raw`. The default is `/tmp/slice4-baseline/raw`. `/tmp` was wiped once during this cycle, so use a folder outside `/tmp` and outside the repository for a run you need to keep.
3. Keep the folder out of Git. Run files store the prompt and system text of every failed attempt.

## Commands

Run from `backend/` with the repository's virtualenv Python.

**Smoke test** (two runs of 37 turns, so both pass turn 36; about 300 calls at the earlier smoke rate of 4.1 per turn, plus one probe call):

```bash
python -m evals.brainbench.baseline.slice4_baseline run --allow-model-calls \
    --arms current --seeds 1000,1001 --repeats 1 --max-turns 37 --concurrency 2 \
    --raw /tmp/slice4-baseline/smoke/raw
```

A smoke data set never produces a verdict. `summarize` marks it `not_a_result_not_the_approved_design`.

**Full baseline** (`current` and `shuffled`, 5 seeds, 5 repeats, 60 turns, D-054):

```bash
python -m evals.brainbench.baseline.slice4_baseline run --allow-model-calls \
    --concurrency 4 --raw "$HOME/slice4-baseline/raw"
```

The chosen model for slice 4 is `gpt-6-luna` (D-090), so add `--provider codex` to both full-set commands. The same data folder cannot mix providers.

**Winner comparison**, later, into the same folder so one manifest guards both sets. It needs the same code and CLI version as the baseline:

```bash
python -m evals.brainbench.baseline.slice4_baseline run --allow-model-calls \
    --arms winner,winner_shuffled --concurrency 4 --raw "$HOME/slice4-baseline/raw"
```

**Score** (no model calls):

```bash
python -m evals.brainbench.baseline.slice4_baseline summarize \
    --raw "$HOME/slice4-baseline/raw" --out /tmp/slice4-baseline/summary
```

**Watch progress:** the job prints a `tail -f` command for its `progress.log` (beside the `--raw` folder unless `--progress` is set). It adds a heartbeat every 2 minutes.

## What stops a job, and resuming

| Exit code | Meaning |
|---|---|
| 0 | Every planned run finished. Some may be `invalid`: check the summary. |
| 75 | Stopped. The log line starting `STOPPING:` says why. |
| 1 | Refused before starting (no permission flag, uncommitted code, failed probe, mixed data set, another job holds the folder). |

The job stops, and kills the runs in progress, when:

- a call's output matches a usage-limit message (D-054). A successful reply of 300 characters or fewer that opens with that wording counts too, so a model reply such as "You've hit your limit" would stop the job by mistake; the run file's `stop_detail` shows the text;
- 3 calls in a row in one run fail all 3 attempts (a backstop for a limit message the pattern does not know);
- any run crashes, because a harness or code fault would repeat in every run;
- the job gets `SIGINT` or `SIGTERM` (`kill <job pid>`). It ends its runs and their calls and writes them as `aborted`. `kill -9` on the job does not: each run has its own process group and goes on calling the model, so end those groups too;
- more than `--max-invalid-runs` runs (default 2) are invalid since this job started. The count starts at zero again on resume.

To resume, run the same command with the same `--raw`. Finished runs (`ok` or `invalid`) are kept. Aborted, failed, unreadable and missing runs run again, and the old file moves to `_archive/`. `--rerun-invalid` also repeats invalid runs; that is a retry of a whole run, so report it. Each invalid run gets one rerun (D-085): if it is invalid again the job stops, and a further `--rerun-invalid` is refused until the owner decides. A run that is repeated spends its calls again from turn 1.

The harness refuses to add runs to a folder when the design, code, settings, model, CLI version or stand-in embedder differ. It checks each finished run file as well as the manifest, so a copied-in or left-over file is refused on resume and listed as `not_from_this_data_set` by `summarize`. **A CLI update between two resumes therefore blocks the resume.** Turn off CLI auto-update for the length of the data set.

## What each run does

- **One process per run.** Patches, settings and log watchers cannot reach another run.
- **Pinned settings (D-077).** Every environment variable the settings object reads is removed, the `.env` lookup points at an empty file, and only the arm's flag is added. A run refuses to start if any slice flag differs from its arm. Other variables stay, so the CLI can sign in.
- **No local personal files.** The persona-file and biography lookups return nothing.
- **Stand-in embedder (D-078).** Words are hashed into a unit vector. No embedding service is needed.
- **No network.** The run process refuses every IP connection; only the CLI child talks to the model. Each run file lists what was refused under `blocked_connections`. On this code that is Qdrant at `127.0.0.1:6333`, which the memory store reaches for while it is built. So a run neither reads nor writes a service running on your machine, and behaves the same whether or not one is up. This covers Python sockets, not a native library that opens its own.
- **One model.** Every call goes to one model through its local CLI, whatever name the pipeline asks for: `claude-opus-5-5` by default, or `gpt-6-luna` with `--provider codex` (D-086). Each `run` command first makes one probe call. For Claude it refuses unless the CLI reports that model. Codex reports no model name, so its probe only shows that the call worked.
- **Counted retries (D-055).** At most 2, after 2 s and 5 s. Every attempt is recorded. A cancelled call is recorded as cancelled, not failed.
- **Codex lost connections.** Codex sends an `error` event each time it loses its connection, then often finishes the turn over HTTPS. Such a call counts as a success if the turn completed. What Codex reported is kept on the attempt as `cli_notices`, and `spent_including_archived` counts `attempts_with_cli_notices`. A failed or unfinished turn is still a failure.
- **Invalid runs (D-055).** A run is `invalid`, and not scored, if on any turn the semantic appraisal never applied a reading. The reason is recorded per turn: it did not run, it was cancelled, the call failed every attempt, or the reply could not be read. The suite's own `system2_completed` flag is kept for reference only.
- **Scoring.** A repeat is pooled only if all five seeds are `ok`. Left-out repeats, invalid runs, archived runs, retries and failed attempts are listed. `spent_including_archived` also counts runs that were later repeated; use it for the retry count D-055 asks you to report. A run killed before it wrote its calls adds only its last reported attempt count. The pass rule is D-048 and D-050.

## Arms

| Arm | Flag on | Text |
|---|---|---|
| `current` | none | in order |
| `shuffled` | none | shuffled by `random.Random(20261030 + seed)` |
| `winner` | `AFFECT_USER_INPUT_ENABLED` | in order |
| `winner_shuffled` | `AFFECT_USER_INPUT_ENABLED` | shuffled |

All four keep `MOOD_STYLE_DRIVE_ENABLED`, `TRUST_EVIDENCE_MODEL_ENABLED` and `PERSONA_VALUE_SCREEN_ENABLED` off.

## What a result can and cannot claim

- **`current` is not `a40f9edc` (D-079).** It is today's `main` with the four slice flags off. In the review's offline comparison with a stand-in model, per-turn mood change differed on 0 of 360 turns in the six runs that completed on both versions. That does not prove the same behavior with a real model, and it does not cover runs that failed.
- **Retrieval is not the product's.** The stand-in embedder ranks by shared words, not meaning. Results do not carry over to a real embedder.
- **No graph database.** BrainBench's service builder uses a mock graph. Each reflection logs `[Reflection] Graph decay failed: object MagicMock can't be used in 'await' expression` (1,173 times in the 50-run offline trial). It is expected here. In two captured 60-turn runs, no prompt contained mock text. With a real model, reflection also extracts facts, and each write to the mock graph fails with `Reflection fact write failed` (48 times in the smoke test), so no fact is kept.
- **Code defaults, not any installation.** A configured install with its own `.env`, persona or biography may behave differently.
- **Replies are collected before they are passed on,** so a failed stream can be retried. This changes timing. Its effect on the mood measure has not been measured.
- **The number of reflections depends on speed.** A new background reflection is skipped while the previous one is still running, so slower replies or a slower machine mean fewer reflections and fewer calls. Same job, same stand-in, only the reflection replies delayed by 0, 0.1 and 0.5 s: 39, 15 and 4 reflections in 60 turns, with all 60 mood changes identical. From the code, nothing a reflection saves is an input to either mood update (the semantic appraisal prompt takes the message only, and the current mood enters afterwards as arithmetic (corrected 2026-12-03; the baseline's recorded turns confirm it); the rule-based update takes the message, mood or the message's tone, trust, recent user messages and the fixed identity rules; the weight adjustment (off under code defaults) uses a tone estimate whose prompt takes the message and mood). The stand-in's reflection replies may leave nothing to save, so this is not shown with a real model.
- **Sampling is the CLI default.** The CLI has no temperature setting.
- **The CLI may make its own side calls** on another model; the earlier probe reported a haiku model beside the pinned one.

## Real smoke test, 2026-12-01

On the Linux machine (D-084) at `9b4bb58b`, with the smoke command above changed in two ways: `--concurrency 1` (approved as one run at a time) and a data folder on that machine. `claude-opus-5-5` was the one model the probe reported; CLI 2.1.332, signed in through claude.ai.

| Result | Value |
|---|---|
| Runs | 2 of 2 `ok` (seeds 1000 and 1001, `current`, 37 turns each, so both passed turn 36) |
| Appraisals applied | 74 of 74 turns |
| Call attempts | 332, plus the probe; 0 failed, 0 retries, no usage-limit message |
| Cancelled | 2 background calls, one per run |
| Calls per turn | 4.49: `INTERPRETATION` 179, `REALIZATION` 93, `EVALUATION` 31, `COMPRESSION` 29 |
| Time | 9.8 minutes; 7.9 s per turn. Median call 2.4 to 4.7 s by role, longest 9.9 s |
| Refused connections | Qdrant only, in both runs |

At this rate a 3,000-turn set takes about 6.6 hours one run at a time, or about 1.7 hours at 4 at once if the CLI keeps the same speed, which is not tested.

Seen in the run logs and expected: the mock graph errors above; 74 `workspace_session_id was not supplied` warnings; the product's reply check rejecting replies that claim memories or details it was not given, which adds reply calls; and one `RuntimeError: Event loop is closed` per run, printed while the process exits after the run finished. No harness process was left behind. The scores are not a result: this is not the approved design.


**Second run and the first real usage limit.** The same command ran again the same day, for the match rule in [`prereg/slice-04-codex-match.md`](../../../prereg/slice-04-codex-match.md). It stopped after seed 1000 and 2 calls of seed 1001 with the usage-limit message above (exit code 75). After the reset, the same command kept the finished run (its file's hash was unchanged), archived the stopped one and ran seed 1001 again. Both runs ended `ok`.


## What each CLI sends the model

Recorded on 2026-12-01 by pointing each CLI at a stand-in server on the same machine, with a fake key (Claude Code 2.1.332) or no sign-in (Codex 0.167.1). No model was called. A signed-in CLI may add text these recordings do not show.

**Claude Code, as this harness calls it:** no tools. For a call with no system prompt from the app, which includes the measured appraisal, it sends its own agent instructions (a one-line identity and about 6,900 characters) and a note of about 900 characters about the working folder, platform and shell. An app system prompt replaces the long block; the identity line and the note remain. So the Opus runs measure Opus under Claude Code's defaults, not Opus alone.

**Codex, left at its defaults:** tool groups for running code and for sub-agents, about 18,000 characters of agent instructions, its skill and sub-agent text, and planted test text from the user settings and from instruction files in both the home and working folders.

**Codex, as this harness calls it** ([`slice4_codex.py`](../../../../../backend/evals/brainbench/baseline/slice4_codex.py)): no tools. A call with an app system prompt sends that text in place of Codex's own instructions. A call without one sends Codex's own instructions, as Claude Code does with its own (D-087). The user settings and the working folder's instruction file were left out. **An `AGENTS.md` in the Codex home folder is still sent**, so the harness refuses to start, and stops a run, if one exists. It also requires a ChatGPT sign-in, removes API key variables, and stops the run if a reply ever contains a tool, command or file item.


## Codex isolation checks, 2026-12-01 (D-086)

On the Linux machine, Codex 0.167.1, before any run with it. Seven real calls of the ten approved.

| Check | Result |
|---|---|
| Stand-in server tells Codex to run `cat` on a test file, harness flags, five tool forms | All five refused as unsupported; nothing ran |
| Control: the same with the shell tool on and no sandbox | The command ran, read the file, and the harness's event check caught the `command_execution` item |
| Real isolated calls | No tool, command or file item in any; asked to read a test file holding a random code, it replied `CANNOT` and the code appeared nowhere; asked to quote instruction files, `NONE` |
| Real calls with an app system prompt | 25 and 49 input tokens, which leaves no room for tool definitions |
| Real tool list | With Codex's own instructions it named three tools; those names are written in those instructions. With an app prompt instead, `NONE` |

Limits. The request a signed-in Codex sends cannot be recorded; the request evidence is from a Codex with no sign-in. On calls without an app prompt, the model reads instructions that mention tools it does not have. The event check sees tools that run: a command that failed to start in the sandbox left no event. On this machine the read-only sandbox cannot start (`bwrap: loopback: Failed RTM_NEWADDR`), and the code-mode helper program is not installed, so neither kind of command could run there anyway; do not count on either elsewhere. A real call with the tools left on could not run code for that second reason, which is why the stand-in control above is the control that counts.

## Codex comparison run, 2026-12-01 (D-086)

On the Linux machine at `d8c245d3`, after the isolation checks: the same command as the second Opus run with `--provider codex`. `gpt-6-luna` through Codex 0.167.1, signed in through ChatGPT.

| Result | Value |
|---|---|
| Runs | 2 of 2 `ok` (seeds 1000 and 1001, `current`, 37 turns each) |
| Appraisals applied | 74 of 74 turns |
| Call attempts | 334, plus the probe; 0 failed, 0 retries, no usage-limit message, no tool item |
| Cancelled | 2 background calls, one per run, as in both Opus runs |
| Calls per turn | 4.51: `INTERPRETATION` 185, `REALIZATION` 76, `EVALUATION` 37, `COMPRESSION` 36 |
| Time | 16.3 minutes; 13.2 s per turn |
| Tokens, over the 332 calls that reported them | input 1,063,466 (613,120 of them cached), output 24,016 (reasoning 6,671) |
| Input tokens per call | 3,689 to 3,950 with no app system prompt; 906 to 1,282 with one |
| Refused connections | Qdrant only, in both runs |

At this rate a 3,000-turn set is about 13,500 calls and 11 hours one run at a time. Several at once has not been tried with Codex, and how these tokens count against the ChatGPT limit was not measured. The run logs hold the mock graph errors, as the Opus logs do.

**Match check** ([rule](../../../prereg/slice-04-codex-match.md), script `slice4_compare`, both written before any Codex output): **FAIL on both parts.**

| Measure | Opus against Opus | Luna against Opus | Limit |
|---|---|---|---|
| Gap (lower is closer) | 0.0073 | 0.0310 (4.2 times) | at most 0.0110 |
| Agreement on direction | 85.1% | 68.9% | at least 80.1% |

Description added after the verdict was known; it is not part of the rule. The baseline's headline measure was **not** computed on these runs, so that the model is not chosen by which one gives the more welcome number.

| Per-turn mood changes | O1 against O2 | Luna against O1 | Luna against O2 |
|---|---|---|---|
| Same direction, of 74 | 63 | 51 | 51 |
| Opposite directions (one up, one down) | 1 | 6 | 4 |
| Correlation (Pearson) | 0.978 | 0.736 | 0.753 |
| Rank correlation | 0.970 | 0.754 | 0.756 |

The average size of a change was 0.0429 (O1), 0.0416 (O2) and 0.0448 (Luna), so the difference is mostly not one of strength. The gap was above the limit in each seed taken alone (0.027 to 0.035). What is compared is each model inside its own CLI, with that CLI's default instructions on the appraisal (D-087), so the difference cannot be split between model and CLI. `gpt-6-luna` ran once, so its agreement with itself is unknown. Nothing here says which model reads mood better.

**Second Luna run (D-089), 2026-12-01.** Same command and code (`d8c245d3`), same CLI, settings and model. 2 of 2 runs `ok`, 74 of 74 appraisals applied, 333 attempts, 0 failed, 0 retries, no usage-limit message, no tool item, 16.6 minutes. The reporting rules were pushed before it started (second addendum to the match rule). No pass mark applies to Luna against itself. The headline measure was not computed.

| Pair, 74 turns | Gap | Same direction | Opposite directions | Correlation | Rank correlation |
|---|---|---|---|---|---|
| Opus against Opus (O1, O2) | 0.0073 | 85.1% | 1 | 0.978 | 0.970 |
| Luna against Luna (L1, L2) | 0.0224 | 78.4% | 4 | 0.822 | 0.822 |
| L2 against O1 | 0.0350 | 63.5% | 10 | 0.643 | 0.665 |
| L2 against O2 | 0.0339 | 59.5% | 7 | 0.664 | 0.669 |

`slice4_compare` with L2 as the candidate printed **FAIL** on both parts: gap 0.0345 (limit 0.0110), agreement 61.5% (at least 80.1%).

- **Luna varies more between its own runs:** its gap with itself is 3.1 times Opus's.
- **Run-to-run variation is not the whole difference from Opus.** Luna's gap with itself (0.022) is smaller than its gap with Opus (0.030 to 0.035). Chosen after seeing the numbers: averaging the two runs of each model per turn still leaves a gap of 0.0299 and 70.3% agreement, and on 17 of 74 turns both Luna runs are more than 0.03 from both Opus runs.
- **What this suggests, not shown:** with Luna the noise band of D-048 would probably be wider, so a small improvement would be harder to detect. How much wider for the headline measure is not known from these runs.
- **Limit:** one pair of runs per model.

**Fault found in the first Luna run, fixed after it** (the second Luna run used the older code on purpose, to repeat the first). Calls that started together each built their own temporary folder, and only the last was removed, so each Codex run left one behind (the tool list and an empty folder). A shared counter could also, in principle, have given two calls with an app system prompt the same instructions file. In these runs such calls came only from the reply-writing role, and the records hold no start times, so an overlap is not ruled out by proof. Folder creation is now locked and each instructions file gets its own name. A refused model no longer leaves a folder either. Both new tests failed before the fix.

## First full attempt on `gpt-6-luna`, stopped 2026-12-01

Started at 14:57 UTC at `cd608e19`, 4 runs at once (D-090). Failed attempts appeared within two minutes: 8 of 109, then 41 of 369 at six minutes. The one-at-a-time runs had none in 667 attempts. Stopped at 15:05 UTC on Aniket's choice (D-091). No run had finished, so no run file and no per-turn mood change was written.

| At the stop | Value |
|---|---|
| Turns started | 104 |
| Call attempts | 505, plus the probe |
| Attempts the harness counted as failed | 60 |

**Cause, from 12 separate test calls** made through the harness's Codex client, 4 at a time, while the job ran (not part of any data set): 5 took 13 to 15 s against about 5 s for the other 7. In each of the 5, ChatGPT refused Codex's WebSocket connection with `403 Forbidden`, Codex retried five times, fell back to HTTPS and completed the turn with exit code 0. The harness treated the `error` event of a retry as a failed call, so it would throw such a result away and call again. The test did not print those 5 replies, and the stopped runs' own error text was never written, so that their 60 failures were this is an inference. Why ChatGPT answered 403 is not known; running several at once is the main change from the earlier runs.

The earlier Codex comparison runs are not affected: they recorded no failed attempt.

**Second fault found while stopping.** The job ignored `SIGINT`, as a `nohup ... &` job does, and had no handler for any stop signal. Each run leads its own process group, so ending only the job would have left four runs calling the model. It was ended with `kill -9` on the job and then on the four groups; nothing was left running. The job now handles both signals itself.

Both faults have tests that failed before the fix. The data is kept at `/data/slice4/full` on the Linux machine and in the research archive. The new attempt starts from turn 1 in a new folder.

## Full run on `gpt-6-luna`: first stop and resume, 2026-12-01

Restarted from turn 1 at 15:11:52 UTC at `bef1d38a`, 4 runs at once. It stopped at 16:08:01 UTC with `repeated_failures` (exit code 75).

| At the stop | Value |
|---|---|
| Finished runs | 12 of 50, all `ok`: 720 of 720 turns, no invalid turn |
| Attempts in finished runs | 3,260; 0 failed, 0 retries, 5 background calls cancelled |
| Attempts with a lost-connection notice | 474 (14.5%), all with a reply. Median 13.9 s against 5.9 s without |
| What tripped the rule | 3 calls in `current` seed 1001 repeat 1, each timing out at 120 s on all 3 attempts (9 attempts) |
| Stopped runs | 4, archived and run again from turn 1. 109 attempts spent in them (41, and last reported counts of 21, 30 and 17) |

This confirms the cause of the first attempt's failures: in finished runs, calls that met `403 Forbidden` on the WebSocket completed with a reply. Why ChatGPT answers 403 is still not known.

**The stop.** Progress stopped between 16:00:47 and 16:02:01. The machine's system log shows network trouble around the same time: DNS dropping to a reduced mode at 16:03:03, then connection timeouts and an unreachable VPN relay until 16:08. So a network fault is the likely cause. It is not shown by the run files: **on a timeout the harness keeps none of the CLI's output.** What caused the network fault, and whether four runs at once played a part, is not known.

**Resume (D-092).** Same command and code at 16:17:37 UTC, 38 runs left. The 12 finished run files had unchanged SHA-256 hashes afterwards. The earlier job log is kept as `job.log.stop1`.

**Paused, 2026-12-01 (D-093).** Stopped with `SIGTERM` at 16:25:46 UTC on Aniket's request: exit code 75, no harness or Codex process left. This is the new stop handling seen on a real run. 12 of 50 runs are finished and `ok` (`current` and `shuffled`, repeat 0 for all five seeds, and repeat 1 for seed 1000), at 4.53 calls per turn and about 16 minutes per run. The 4 runs in progress are `aborted` and run again on resume; 449 attempts were spent in them, besides the 109 of the first stop. The data folder was copied to the research archive with matching file hashes.

To resume, on the same machine: check that `codex --version` still prints `codex-cli 0.167.1`, that Codex is signed in and that the clone is still at `bef1d38a` with no changes. **Do not pull.** A different version or code is refused. Then, in `/data/slice4/full2`, save `job.log` under a new name and start `full.sh` detached. At the earlier pace the 38 remaining runs take about 2 hours 40 minutes.

## Full run on `gpt-6-luna`: moved to a Mac, 2026-12-02

Aniket asked for the remaining calls to run on the Mac and chose to finish the 38 runs left, keeping the 12 from the Linux machine, with a separate Codex home folder (D-094). **So one data set now comes from two machines.**

Checked before the start, none of it with a real call:

| Check | Result |
|---|---|
| Against the data set's manifest | Same code tree, settings fingerprint, model, `codex-cli 0.167.1` and embedder, so the harness accepted the data |
| Run code | A separate clone at `bef1d38a`, no changes, so edits in the working checkout cannot reach a run |
| Compiled `cognitive_rust` extension | Built earlier on the Mac; its sources and dependencies have not changed since |
| Codex home | A new folder holding only the sign-in Aniket made, with no instruction files or settings; preflight passed |
| Forced command, stand-in server, repeated on macOS | With the shell tool left on, the command ran and the event check caught it; with the harness flags all five forms were refused |
| The working data | A copy of the paused archive, identical before the start; the 12 finished files are hashed |

The forced-command check was repeated because the sandbox cannot start on the Linux machine and can on macOS.

Started 15:37:58 UTC, 4 runs at once, with `caffeinate` holding off sleep. What differs from the first 12 runs: operating system, processor architecture, and possibly Python and library versions (the Linux machine was off, so they were not compared). Machine speed changes the number of reflections, which was not seen to change mood with the stand-in (see above). The request a signed-in Codex sends cannot be recorded; the closest check is below.

**After the first 4 Mac runs.** Turn-1 calls of the same seed, role and prompt size on both machines: input tokens identical in all 9 kinds (3,694 to 3,900 with no app system prompt, 926 with one). The simulated user's own values were identical over 60 turns for those seeds and arms. This is good evidence, not proof, that the two send the same request. The 4 runs were all `ok`: 240 of 240 turns, 1,077 attempts, 0 failed, 4 background calls cancelled, 4.49 calls per turn, 17.1 minutes per run, lost-connection notices on 13.1% of attempts, all with a reply.

**Paused, 2026-12-02 (D-095).** Stopped with `SIGTERM` at 17:30:16 UTC on Aniket's request: exit code 75, no harness or Codex process left.

| At the pause | Value |
|---|---|
| Finished runs | 36 of 50, all `ok` (12 from the Linux machine, 24 from the Mac); the 12 Linux files unchanged |
| The 24 Mac runs | 6,485 attempts, 0 failed, 0 retries, 12 background calls cancelled, 4.5 calls per turn, median 18.1 minutes per run (longest 19.6), lost-connection notices on 6.5% of attempts |
| Stopped runs | 4, `aborted`, to run again from turn 1; 167 attempts spent in them (last reported counts) |
| Backup | A second copy of the data folder in the research archive, identical file for file |

**To resume**, on the Mac, on the charger with the lid open: check that no harness process is running, that Codex is still signed in under the separate home folder and that the run clone is at `bef1d38a` with no changes. Do not rebuild or upgrade anything in the virtualenv the run uses until it is done; the data folder's `venv_at_pause.txt` lists what was installed. Save `job.log` under a new name, then start `full_mac.sh` detached under `caffeinate -ims`; `mac_progress.py` beside it reports progress. `full_mac.sh` now puts the Codex 0.167.1 release itself first on the path, so a Codex update does not change the version. 14 runs are left, about 3,800 calls and 1 hour 10 minutes.

**Do not resume on the Linux machine.** Its data folder is now behind this one, and running it would make a second, diverging set. D-097 later moved the run back there into a new folder; this old folder still must not run.

**Restart attempt, 2026-12-03 (D-096).** The checks before the start passed: the 36 finished files unchanged, the run clone clean at `bef1d38a`, Codex 0.167.1 signed in through ChatGPT, and the same Python and package versions as at the pause. The Mac ran on battery, on Aniket's choice. Stopped with `SIGTERM` at 05:16:09 UTC, 15 minutes after the start: exit code 75, no harness or Codex process left.

| The 15 minutes | Value |
|---|---|
| Progress | 18 turns across the 4 runs, no run finished (the 2026-12-02 session averaged about 13 turns a minute) |
| Attempts | 76, of which 21 failed; counted at 1 of 20 after 6 minutes, 5 of 27 after 8, 17 of 60 after 11 |
| Network while running | two samples of pings to the local router lost 2.5% and 10%, averaging 52 to 58 ms |
| Network just after the stop | one sample, no pings lost, averaging 20 ms |
| Finished results | 36, all `ok`, files unchanged |

Why the calls failed is not known: a stopped run keeps its attempt count and no record of its calls. The network is the likely cause and one clean sample does not show it is fixed. The stop was decided on speed and failure counts; no outcome was read. These 76 attempts bring those spent in stopped runs to 801.

**Before the next start,** check that pings to the router are not being lost, and watch the first 5 minutes: stop again if attempts fail repeatedly or turns come far below 13 a minute. `job.log.stop-mac1` is already taken, so save this session's `job.log` as `job.log.stop-net1`.

**Moved back to the Linux machine, 2026-12-03 (D-097).** A second network reading on the Mac, about two hours after the stop, lost no pings, but setting up a secure connection still took 0.5 to 3 seconds. On the Linux machine's wired link it took 0.12 to 0.19 seconds, and a download test ran at 35 to 40 Mbit/s against 5 to 8 on the Mac. Neither reading includes a model call.

The Mac data folder was copied to a new folder, `full3`, on the Linux machine: 133 files, the same combined hash on both sides, and all 36 finished results matching their recorded hashes. The run clone there was clean at `bef1d38a`, with Codex 0.167.1 signed in through ChatGPT, no global instruction file, and no package installed or changed since its earlier session. The Mac's job script was renamed so that copy cannot be started by habit. Started 07:35:29 UTC, 14 runs, 4 at once.

The report has to give the split by machine: 12 runs from the Linux machine, 24 from the Mac, and the rest from the Linux machine. The Linux virtualenv is Python 3.12.3 and the Mac's is 3.13.18.

**Finished, 2026-12-03.** The 14 runs ended at 08:40:26 UTC with exit code 0: 840 turns, 3,767 attempts, 1 failed and retried, 0 invalid runs. The folder was copied back to the research archive, 172 files with the same combined hash on both sides, and the 36 earlier results unchanged. Scores and limits are in [`RESULTS.md`](RESULTS.md).

## Not verified

- Which stream the Claude CLI prints its usage-limit message on. It has been seen once for real (below): exit code 1, `You've hit your 5-hour limit · resets 7:30pm (Asia/Kolkata)`, and the harness stopped on it. Codex's limit message has not been seen; the patterns come from strings in its program.
- How Claude Code behaves with 4 to 6 runs at once. Codex at 4 at once is covered by the full run above.
- What the CLI printed in a call that timed out: the harness does not keep it.
- How many calls a full run will make. The smoke test made 4.49 per turn, which is about 13,500 for the baseline (`current` and `shuffled`) and the same again for the winner comparison, before retries. The number depends on reply speed (see above), so running several runs at once may change it.
- How often a real model's appraisal cannot be read. The smoke test saw none in 74 turns, which still allows a rate of up to about 4% per turn (95% bound). One unreadable reply makes its run invalid, and at 0.1% per turn about 3 of 50 runs would be expected to be invalid. A repeat with an invalid run is left out, so the baseline gives no verdict until those runs are repeated with `--rerun-invalid`.

## Tests

Offline checks on 2026-12-01, none with a real model:

- **Full-size trial:** the approved design (`current` and `shuffled`, 5 seeds, 5 repeats, 60 turns) at concurrency 4, with the stand-in labelling every turn `REMEMBER`. All 50 runs finished `ok` on the final code: 3,000 turns, 9,575 attempts, 0 failed, 0 invalid, 23 background calls cancelled, and Qdrant refused in all 50. Its scores are noise from a stand-in and are not reported.
- **Trace of one 20-turn run:** one network connection attempted (Qdrant), every database inside the run's temporary folder, one other write (the run file), and no read of a persona file, biography or `.env`, though all three exist in the checkout. In a control, the same tracer did record ordinary reads there.
- **Prompt scan:** every prompt of two 60-turn runs (`CHAT` 270, `REMEMBER` 183) had no mock text, home path, owner name or email address. The same scan found all 60 appraisal prompts in each.

- **On the Linux machine for the full run (D-084), same day, at `9b4bb58b`:** the harness and doc-drift tests passed (54 of 54). All four command blocks above then ran in order with the stand-in, changing only the data folders and the CLI path: the smoke test (2 runs, 74 turns), both full sets (100 runs, 6,000 turns, all `ok`, 0 failed attempts) and `summarize`. The refusing `claude` stand-in first on `PATH` logged no call. Its verdicts are noise and are not reported. Against the 50-run Mac trial, all 3,000 mood changes of the `current` and `shuffled` arms were identical, while calls differed (13,521 against 9,575) because of the reflection count above.

`backend/tests/test_slice4_baseline.py` runs the real `ClaudeCodeClient` against [`tests/fixtures/fake_claude_cli.py`](../../../../../backend/tests/fixtures/fake_claude_cli.py) and, for the end-to-end cases, starts the real harness processes. No test calls a model.

**One unexplained hang in CI.** On `91a7f38a` (2026-12-01) the backend tests stopped making progress on Linux (cancelled by hand after 24 silent minutes) and on macOS (cancelled at the job's 35-minute limit). On Linux the last test reported was `test_api_keys_never_reach_a_run`; the next in order is the end-to-end Codex test. That test then passed 40 times in a row on a Mac and 61 times on the Linux machine, and later CI runs with the same temporary-folder change passed. The cause is not known.

**No independent review of this fix.** A cold critic pass was started on 2026-12-01 and stopped at Aniket's request before it reported. There is no verdict. The checks above and the tests are the author's own.
