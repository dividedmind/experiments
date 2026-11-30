# Feedback on the skill, from the run that produced this example

These are the analyzer's own notes on problems it hit with `appmap-analyze` and the AppMap tools.
They are lightly edited and are not part of the demo. Versions: AppMap CLI 3.207.0, appmap-python
4.0.0, Python 3.12, skills at `getappmap/skills@c1a83ad`.

1. **Report delivery from a subagent.** Phase 7 says to write and commit `report.md`, but the
   Claude Code subagent harness refuses to let subagents write `.md` report files. The skill could
   say what to do when the report cannot be written, for example return it as text.
2. **Dunder methods are invisible.** The Python agent records no `__init__`, `__str__`,
   `__iter__` or `__call__`. `analyze.mjs coverage` therefore shows ❌ for changed constructors and
   `__str__` methods that the tests do run, and the skill does not warn about this.
3. **Value-only changes pass the compare.** `review.mjs compare` reported "0 changed" for finding
   #7 because only a return value differed. The skill could say: when base and head test results
   differ but the compare is clean, check the recorded values.
4. **Tests that don't import on base.** The base run aborted because head's `test_viewer.py`
   imports a function that base lacks. It needed `--continue-on-collection-errors`. Phase 6 could
   mention that existing tests changed in the range may fail to collect on base.
5. **The noise check came too late.** On the first full suite run, 10 recordings were over 1 MiB,
   and the recorder's slowdown made `test_bit_timing` tests time out, so they produced no
   recordings. That run took 12 minutes; after the exclusions it took about 1 minute. The skill
   could suggest running the noise check on a few of the largest tests before the first full run.
6. **`coverage` rereads `tmp/appmap`.** By Phase 3, `tmp/appmap` also holds the new tests'
   recordings, so the "existing suite only" coverage was lost and had to be rebuilt from copies.
   The skill could say to save the suite-only coverage before writing new tests.
7. **`coverage` resolves `--base` in the cwd.** Run from outside the repository, it failed with
   "Could not access 'v4.4.2'".
8. **Recording names collide.** Function-style pytest tests are recorded as
   `<test_name>.appmap.json`, with no module prefix, so two modules can produce the same name.
   Indexing also creates a directory of the same name next to each recording.
9. **Recorder-induced failures worth listing in Phase 5.**
   - `test_bus_attempts_self_cleanup` fails under recording, apparently because the recorder keeps
     a reference to the bus so it is never garbage-collected.
   - Polling tests time out under recording (pcan and kvaser `recv_no_message`).
10. **Phase 0 depends on optional extras.** A plugin's tests are silently skipped when its package
    is not installed. Installing `gs_usb` later uncovered finding #5. The skill could tell agents
    to install the extras for the code in scope.
11. **Smaller points.**
    - The Skill tool listed the skill only partway through the run.
    - Bash blocks a foreground `sleep`, so waiting for the background recording needed an
      `until` loop.
    - The proxy variables had to be unset for the socket tests.
    - Console-script tests needed the virtualenv's `bin` directory on `PATH`.
