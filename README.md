# Example: an `appmap-analyze` report on a real release

This is what the [`appmap-analyze`](https://github.com/getappmap/skills/tree/main/appmap-analyze)
skill produced when it was pointed, blind, at a real open-source change:
**[python-can](https://github.com/hardbyte/python-can)**, everything merged on `main` between the
`v4.4.2` release and 2024-10-09 (23 commits, 21 source files, +377/−169). That snapshot is what
was about to ship as 4.5.0.

**→ Start with [the report](report.md).**

## What you are looking at

[AppMap](https://appmap.io) records what a program actually does while it runs: every function
call, its arguments and return values, the thread it ran on, and any exception it raised. A
recording is called an AppMap, and the `.appmap.json` files under [`evidence/`](evidence/) are
AppMaps. The AppMap extensions for VS Code and JetBrains open them as interactive diagrams.

`appmap-analyze` is an agent skill. You ask Claude something like "analyze what changed since the
last release", and the skill does the following:

1. It records the project's own test suite.
2. It finds which changed code those tests never ran.
3. It writes the missing tests. Where the code talks to hardware or another service, it builds
   in-process fakes from the project's own code.
4. It records the same tests on the old and the new revision, and compares them.
5. It queries the recordings for bugs. It reruns every claim without the recorder.
6. It writes a findings-first report. Each finding links to the recording that proves it.

The new tests are ordinary pytest tests the project can keep; they are the regression tests the
report's **Fix** sections name.

## Highlights for a first read

- **#1 — a break for third-party plugins, proved by comparing the two revisions.** The same test
  was recorded on 4.4.2 and on the new code. Old recording: the plugin's sender runs and makes 11
  sends. New recording: a `TypeError`, and the recorded arguments show *why*. The new `autostart`
  flag arrives in the plugin's `modifier_callback` slot as `modifier_callback=True`.
- **#2 — a count that proves an absence.** A deferred periodic sender's thread runs and returns
  having sent **0** messages, next to a control that sends 11. The recording also shows the
  SocketCAN path doing the opposite (`count=30` sent at `start()`), so the bug is an inconsistency
  between backends, not a design choice.
- **#7 — a bug that only a recorded value shows.** The structural diff of the two runs is clean:
  the same functions were called. The bug shows only in a recorded return value:
  `'timing': can.BitTiming(…)` on 4.4.2, `'timing': None` on the new code. It came in under a
  commit titled "improve TestBusConfig".
- **Hardware the container doesn't have.** SocketCAN's kernel scheduler and a USB adapter were
  exercised through fakes the analysis wrote ([`python-can/test/fake_peers.py`](python-can/test/fake_peers.py)).
- **Honest accounting.** The report's "What the recordings showed" table says which findings the
  recordings *found* and which they only *confirmed*, and which rest on a failing test alone.

## How this example was made (blind)

The point of an example is to show what a user gets, so the analysis had to be blind:

- **Lower-profile target.** `python-can` was chosen over a household-name library so the model
  would not already "know" the bugs in this release.
- **No future in the checkout.** The checkout given to the analyzer was cut at the snapshot
  (`a39e63ea`). It held only `main` up to that commit and the `v4.4.2` tag, with no later commits,
  tags or changelogs.
- **Fresh agent, neutral prompt.** The analysis ran in a fresh Claude Code subagent that had none
  of the context in which the target was picked, with the prompt below. It was told not to consult
  the upstream repository, issue tracker, later releases or the web.
- **Report as written.** The report is the subagent's text, with two mechanical changes. The
  subagent harness would not let it write `.md` files, so its report text was saved for it. And the
  links into the python-can source were rewritten to GitHub permalinks at the snapshot, so they
  work from this repository.
- **The run itself.** About 30 minutes, ~100 tool calls. Each side records 485+ tests.

<details>
<summary>The prompt the analyzer was given</summary>

> Please run a full AppMap runtime analysis, using the **appmap-analyze** skill, of the python-can
> checkout at `/home/user/work/python-can`. Scope: everything that changed on `main` (checked out,
> HEAD a39e63ea) since the `v4.4.2` release tag, i.e. a pre-release audit of what is going into the
> next release. Follow the skill's procedure end to end (all phases, including writing scenario
> tests and the base/head comparison where it applies) and write its report.
>
> (Then: where the skill and the CLI are installed; that the container has no CAN hardware and an
> HTTPS proxy; the ground rules above; where to put the report; and what to reply with.)

</details>

## In hindsight: what happened upstream

Checked against python-can `main` on 2026-11-30, by rerunning the analysis's new tests on it:

| # | Finding | Upstream since |
| --- | --- | --- |
| 1 | Plugins written for 4.4 get a `TypeError` from `send_periodic` | Shipped in 4.5.0; the call is unchanged on `main` |
| 2 | Deferred start with a `duration` sends early or not at all | **Fixed 9 days after the snapshot**, before 4.5.0 ([#1871](https://github.com/hardbyte/python-can/pull/1871): "Set end_time in ThreadBasedCyclicSendTask.start()") |
| 3 | SocketCAN task stopped before start raises `AttributeError` | Unchanged on `main` |
| 4 | gs_usb adapter opened by name fails | Now a clear `CanInitializationError` instead of a `TypeError`; opening by name is still not supported |
| 5, 8 | gs_usb no-device shutdown; `send()` pads the caller's message | Not rechecked: the gs_usb driver was reworked since, and the fake adapter no longer fits it |
| 6 | `can.__version__` unset when not pip-installed | Unchanged on `main` |
| 7 | `timing=None` no longer builds a bit timing | Unchanged on `main` |
| 9 | CLI inverted filter drops the mask | Unchanged on `main` |

Upstream later fixed several other bugs in code nearby: a `ThreadSafeBus` periodic-send race, and
`Notifier` delivering messages after `stop()`. The analysis did not report those. They sit in code
the release did not change, which the analysis did not target.

## Files

| Path | What |
| --- | --- |
| [`report.md`](report.md) | The report |
| [`evidence/base/`](evidence/base/), [`evidence/head/`](evidence/head/) | The recordings the report cites, on `v4.4.2` and on the snapshot |
| [`python-can/test/`](python-can/test/) | The tests written for the analysis: fakes, both-revision tests, `autostart` tests |
| [`python-can/appmap.yml`](python-can/appmap.yml) | The recording config the analysis settled on, with a reason for each exclusion |
| [`python-can/patches/`](python-can/patches/) | The config and tests as `git am` patches onto `a39e63ea` |
| [`skill-feedback.md`](skill-feedback.md) | Problems the analyzer hit with the skill and the tools (for the skill's authors, not part of the demo) |

To reproduce: clone python-can, `git checkout a39e63ea`, then
`git am <this repo>/python-can/patches/*.patch`, and follow the record commands at the end of the
report.
