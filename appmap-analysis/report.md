# AppMap Runtime Analysis — python-can, `v4.4.2`..`main` (next release)

**Revisions:** `main` @ `a39e63ea` vs `v4.4.2` @ `478f8b87` · **Date:** 2026-11-30 ·
**Commits:** 23. The ones with findings are `7a3d23fa` Add autostart option to `BusABC.send_periodic()` (#1853) ·
`aeff58dc` gs_usb command-line support (#1790) · `78e4f81f` use setuptools_scm (#1810) ·
`2c90f9f8` improve TestBusConfig (#1804). The other 19 cover CI, docs, typing, ASC/TRC/Message
formatting speed-ups, Kvaser/PCAN/NI-CAN/socketcand fixes and CLI filter refactoring.

**Method:** runtime analysis. The whole test suite plus 30 new scenario tests were recorded with
AppMap (Python agent 4.0.0, CLI 3.207.0) once on `main` (489 recordings) and once on `v4.4.2`
(485) in the same checkout. The tests whose result differs between the two were compared with
appmap-review's ad-hoc mode. The full invocation is at the end.

> ⚠️ **How this analysis works (made with the beta `appmap-analyze` skill).** AppMap records
> every call python-can makes while a test runs, with argument and return values. There was no
> committed baseline, so one was made: the same tests were recorded on the `v4.4.2` source and
> on `main`. Most of what changed in this range talks to hardware that a Linux container does
> not have, so the analysis added in-process fakes ([`test/fake_peers.py`](../test/fake_peers.py))
> of a SocketCAN broadcast-manager socket, a gs_usb adapter, and a third-party interface plugin
> written for 4.4. It also added two test files: [`test/test_release_compat.py`](../test/test_release_compat.py),
> which runs unchanged on both revisions, and [`test/test_cyclic_autostart.py`](../test/test_cyclic_autostart.py),
> which covers the new `autostart` option. Each new test asserts the behavior a caller should get.
> **The 10 new tests that fail on `main` are the findings below, not test bugs.** Both revisions ran
> on `main`'s installed dependencies; the only dependency change in the range is the build backend.
> The IXXAT, Kvaser, NI-CAN and socketcand changes need vendor libraries and were not run.

## What the code does

The next release lets a program create a periodic sender without starting it
(`bus.send_periodic(msg, period, autostart=False)`, then later `task.start()`). The command-line
tools can open a candleLight/gs_usb adapter by number (`-c 0`). PCAN FD reception no longer fails
when the adapter reports an invalid frame. The CLI tools parse `--filter` differently. The package
version now comes from the installed package metadata instead of a constant, and message text and
ASC log files are rendered faster. In every case tested, message text, ASC and TRC output, the
asyncio notifier and CLI filter parsing behave as in 4.4.2.

## Summary

| Severity | Findings | Action required |
| --- | --- | --- |
| 🔴 High | 1 | #1: third-party interface plugins break on every `send_periodic` call. Fix before release. |
| 🟡 Medium | 3 | #2, #3: `autostart=False` tasks misbehave with both scheduler kinds. #4: a gs_usb adapter opened by name no longer opens. |
| 🟢 Low | 5 | #5–#7 are new in this range; #8 and #9 were already in 4.4.2. |

#1 blocks the release. It breaks a documented extension point for every installed plugin that
overrides periodic sending, with a `TypeError` on the first call. The most important action is to
stop passing `autostart` positionally to `_send_periodic_internal`. Fix #2 and #3 in the same
change: `autostart` is new in this release and has no users yet.

## Findings

### 1 · 🔴 HIGH — Interface plugins written for 4.4 can no longer send periodic messages

**File:** [can/bus.py:280](../can/bus.py#L280) · **Evidence:** *base/head difference* and
*failing test*, `test_send_periodic_on_legacy_plugin_interface`
([base](evidence/base/test_send_periodic_on_legacy_plugin_interface.appmap.json),
[head](evidence/head/test_send_periodic_on_legacy_plugin_interface.appmap.json), event 6) ·
introduced by `7a3d23fa`

**Background.** python-can loads interface drivers from other packages, called plugins (see
`doc/plugin-interface.rst`). `doc/internal-api.rst` invites a driver to override
`BusABC._send_periodic_internal` so that it can use its hardware scheduler; `bus.send_periodic()`
calls this hook to start a periodic sender. In 4.4.2 the hook was called as
`(msgs, period, duration, modifier_callback)`.

![The same test on 4.4.2 and on main: the plugin call that now raises, and the sender thread that no longer runs](diagrams/1-plugin-break.png)

<sub>Diagram drawn from the recordings with the appmap-diagram skill; the page is [`diagrams/1-plugin-break.html`](diagrams/1-plugin-break.html) and its notes are [`diagrams/1-plugin-break.notes.json`](diagrams/1-plugin-break.notes.json).</sub>

```
$ node analyze.mjs tree evidence/base/test_send_periodic_on_legacy_plugin_interface.appmap.json --params --focus send_periodic --depth 3
BusABC#send_periodic(msgs=can.Message(timestamp=0.0, arbitration_…, period=0.01, duration=None, store_task=True, modifier_callback=None) -> <can.broadcastmanager.ThreadBasedCyclic…   <thread 1>
  LegacyPluginBus#_send_periodic_internal(msgs=[can.Message(timestamp=0.0, arbitration…, period=0.01, duration=None, modifier_callback=None) -> <can.broadcastmanager.ThreadBasedCyclic…
    CyclicSendTaskABC._check_and_convert_messages(…) -> (can.Message(timestamp=0.0, arbitration…
    ThreadBasedCyclicSendTask#start -> None
$ node analyze.mjs tree evidence/base/test_send_periodic_on_legacy_plugin_interface.appmap.json --focus _run --depth 2
ThreadBasedCyclicSendTask#_run   <thread 461>
  11x LegacyPluginBus#send

$ node analyze.mjs tree evidence/head/test_send_periodic_on_legacy_plugin_interface.appmap.json --params --focus send_periodic --depth 3
BusABC#send_periodic(msgs=can.Message(timestamp=0.0, arbitration_…, period=0.01, duration=None, store_task=True, autostart=True, modifier_callback=None)  !! TypeError: LegacyPluginBus._send_periodic_internal() takes from 3 to 5 positiona…   <thread 1>
  LegacyPluginBus#_send_periodic_internal(msgs=[can.Message(timestamp=0.0, arbitration…, period=0.01, duration=None, modifier_callback=True)  !! TypeError: LegacyPluginBus._send_periodic_internal() takes from 3 to 5 positiona…
```

The appmap-review compare of the two recordings says the same thing in two lines:
"changed function call `bus#send_periodic` to return exception! instead of
can.broadcastmanager.ThreadBasedCyclicSendTask" and "removed function call `broadcastmanager#_run`
… removed function call `fake_peers#send`".

**What is right.** The built-in interfaces (SocketCAN, IXXAT, the default thread-based sender) were
all updated to the new parameter list, and their periodic sending works.

**What is off.** With any plugin that overrides the hook using the 4.4 signature,
`bus.send_periodic(msg, 0.1)` raises `TypeError: … takes from 3 to 5 positional arguments but 6
were given`, and nothing is sent. `BusABC.send_periodic` now passes `autostart` as the fourth
*positional* argument, the slot 4.4 drivers use for `modifier_callback`; the recording shows
`modifier_callback=True` arriving at the plugin. A plugin whose override accepts `*args`/`**kwargs`
would instead receive `True` as its modifier callback.

**Fix.** Pass the arguments by keyword, put `autostart` after `modifier_callback`, and pass it only
when it is not the default. 4.4 drivers then keep working unless a caller asks for the new option.
Alternatively, check the override's signature once and raise a clear error that names the plugin.
Regression test: `test_release_compat.py::test_send_periodic_on_legacy_plugin_interface`.

### 2 · 🟡 MEDIUM — A periodic sender started some time after it was created stops early or never sends

**File:** [can/broadcastmanager.py:302](../can/broadcastmanager.py#L302) · **Evidence:** *count*,
`test_thread_task_deferred_start_sends_for_duration`
([recording](evidence/head/test_thread_task_deferred_start_sends_for_duration.appmap.json), event 64);
control `test_thread_task_not_started_sends_nothing`
([recording](evidence/head/test_thread_task_not_started_sends_nothing.appmap.json), event 70) ·
introduced by `7a3d23fa` (the underlying cause, computing the end time in the constructor, is older)

**Background.** `send_periodic(msg, period, duration=…, autostart=False)` creates a sender that
should send for `duration` seconds once the program calls `task.start()`. Every interface without
a hardware scheduler uses the thread-based sender, `ThreadBasedCyclicSendTask`.

![The deferred start on main: the sender thread runs and returns without a single send](diagrams/2-deferred-start.png)

<sub>Diagram drawn from the recordings with the appmap-diagram skill; the page is [`diagrams/2-deferred-start.html`](diagrams/2-deferred-start.html) and its notes are [`diagrams/2-deferred-start.notes.json`](diagrams/2-deferred-start.notes.json).</sub>

```
$ node analyze.mjs tree evidence/head/test_thread_task_deferred_start_sends_for_duration.appmap.json --params --hide …
BusABC#send_periodic(…, period=0.01, duration=0.3, store_task=True, autostart=False, modifier_callback=None) -> <can.broadcastmanager.ThreadBasedCyclic…   <thread 1>
ThreadBasedCyclicSendTask#start -> None   <thread 1>
ThreadBasedCyclicSendTask#_run -> None   <thread 461>
ThreadBasedCyclicSendTask#stop -> None   <thread 1>
test_cyclic_autostart._drain(bus=<can.interfaces.virtual.VirtualBus obje…) -> 0   <thread 1>

$ node analyze.mjs tree evidence/head/test_thread_task_not_started_sends_nothing.appmap.json --focus _run --depth 2
ThreadBasedCyclicSendTask#_run   <thread 460>
  11x VirtualBus#send
```

The sending thread ran and returned without calling `send` once. The task was created with
`duration=0.3` and started 0.4 s later, by which time its end time had already passed. In the
control, with no duration, the same thread sends 11 messages in 0.1 s. The SocketCAN kernel
scheduler behaves the other way. The recording of `test_bcm_task_deferred_start_sets_up_kernel_task`
([recording](evidence/head/test_bcm_task_deferred_start_sets_up_kernel_task.appmap.json)) shows
`build_bcm_transmit_header(can_id=7, count=30, …)` sent at `start()`, so the 0.3 s run begins when
the program asks for it. The same program therefore behaves differently on a SocketCAN bus than on
every other bus.

**What is right.** Without a `duration`, deferred start works (see the control), and nothing is sent
before `start()`.

**What is off.** A program that prepares its periodic messages up front and starts them later
sends fewer messages than it asked for, or none, and gets no error. Without the recorder the test
received 0 messages where about 30 were expected. Restarting a stopped task has the same problem.
That was already true in 4.4.2, but it is much more likely to bite now that deferred start is an
advertised option.

**Fix.** Compute `end_time` in `start()` from `self.duration`, not in `__init__`. Regression test:
`test_cyclic_autostart.py::test_thread_task_deferred_start_sends_for_duration`.

### 3 · 🟡 MEDIUM — Closing a SocketCAN bus that holds an unstarted periodic task raises and leaves its sockets open

**File:** [can/interfaces/socketcan/socketcan.py:353](../can/interfaces/socketcan/socketcan.py#L353) ·
**Evidence:** *recorded exception*, `test_bcm_task_stop_before_start`
([recording](evidence/head/test_bcm_task_stop_before_start.appmap.json), event 3) and
`test_bcm_task_modify_before_start` ([recording](evidence/head/test_bcm_task_modify_before_start.appmap.json));
the shutdown path is *source only* · introduced by `7a3d23fa`

**Background.** On Linux, SocketCAN hands periodic messages to the kernel's broadcast manager.
`CyclicSendTask._tx_setup` sends the set-up command and, as a side effect, sets `self.flags`,
which `stop()` and `modify_data()` need. With `autostart=False`, `_tx_setup` is skipped.

![Stopping a SocketCAN task that was never started, and the shutdown path that leads there](diagrams/3-bcm-stop-before-start.png)

<sub>Diagram drawn from the recordings with the appmap-diagram skill; the page is [`diagrams/3-bcm-stop-before-start.html`](diagrams/3-bcm-stop-before-start.html) and its notes are [`diagrams/3-bcm-stop-before-start.notes.json`](diagrams/3-bcm-stop-before-start.notes.json).</sub>

```
$ node analyze.mjs tree evidence/head/test_bcm_task_stop_before_start.appmap.json
CyclicSendTaskABC._check_and_convert_messages   <thread 1>
CyclicSendTask#stop  !! AttributeError: 'CyclicSendTask' object has no attribute 'flags'   <thread 1>
```

```
with can.Bus(interface="socketcan", channel="can0") as bus:
    bus.send_periodic(msg, 0.1, autostart=False)       # task stored on the bus, never started
# __exit__ -> SocketcanBus.shutdown()                   socketcan.py:733  (source)
#   -> BusABC.shutdown() -> stop_all_periodic_tasks()   bus.py:364        (source)
#        -> CyclicSendTask.stop()  !! AttributeError    (recorded)
#   x  BCM sockets and the raw CAN socket are never closed (socketcan.py:734-738)
```

**What is right.** A task that is started before it is stopped behaves exactly as before: the fake
kernel recorded `TX_SETUP` and then `TX_DELETE`.

**What is off.** A program that creates a deferred task and closes the bus before starting it gets
an `AttributeError` from `shutdown()`, and the bus's sockets stay open. The same happens when it
leaves a `with` block or hits an error first. `modify_data()` before `start()` fails the same way.
At that point the bus is already marked as shut down, so calling `shutdown()` again does not close
the sockets either.

**Fix.** Set `self.flags` in `__init__`, since it depends only on the messages, and make `stop()` on
a task that was never started do nothing. Regression tests:
`test_cyclic_autostart.py::test_bcm_task_stop_before_start` and `::test_bcm_task_modify_before_start`.

### 4 · 🟡 MEDIUM — Opening a gs_usb adapter by name, the 4.4 way, now fails with a `TypeError`

**File:** [can/interfaces/gs_usb.py:42](../can/interfaces/gs_usb.py#L42) · **Evidence:**
*base/head difference*, `test_gs_usb_open_with_channel_name_only`
([base](evidence/base/test_gs_usb_open_with_channel_name_only.appmap.json),
[head](evidence/head/test_gs_usb_open_with_channel_name_only.appmap.json)) · introduced by `aeff58dc`

**Background.** In 4.4.2, `can.Bus(interface="gs_usb", channel="candleLight", bitrate=…)` without
`index`, `bus` or `address` opened the first adapter found. The new command-line support uses
`channel` as the adapter number when none of those three is given.

![Opening a gs_usb adapter by name on 4.4.2 and on main](diagrams/4-gs-usb-by-name.png)

<sub>Diagram drawn from the recordings with the appmap-diagram skill; the page is [`diagrams/4-gs-usb-by-name.html`](diagrams/4-gs-usb-by-name.html) and its notes are [`diagrams/4-gs-usb-by-name.notes.json`](diagrams/4-gs-usb-by-name.notes.json).</sub>

```
$ node analyze.mjs tree evidence/base/test_gs_usb_open_with_channel_name_only.appmap.json --params --hide _rename_kwargs,load_config,_get_class_for_interface --depth 2
interface.Bus(channel=candleLight, interface=gs_usb, …, kwargs={'bitrate': 250000}) -> <can.interfaces.gs_usb.GsUsbBus object …   <thread 1>
  FakeGsUsb.find(bus=None, address=None) -> FakeGsUsb('A', bus=1, address=4)
  FakeGsUsb#set_timing(kwargs={'prop_seg': 1, 'phase_seg1': 12, 'phas…) -> None
  FakeGsUsb#start(flags=0) -> None
  …
$ node analyze.mjs tree evidence/head/test_gs_usb_open_with_channel_name_only.appmap.json --hide _rename_kwargs,load_config,_get_class_for_interface
interface.Bus  !! TypeError: '<=' not supported between instances of 'int' and 'str'   <thread 1>
  FakeGsUsb.scan
```

**What is right.** `can_logger -i gs_usb -c 1` now opens the second adapter; in 4.4.2 it opened the
first (`test_gs_usb_open_from_command_line_channel` fails on base and passes on head). This works
because the config loader turns `"1"` into an integer.

**What is off.** Programs and config files that name the adapter now fail with an unhelpful
`TypeError` instead of opening it. That includes `channel="candleLight"`, a device name, and the
docs' own `channel=dev.product` without `index`.

**Fix.** Use `channel` as the index only when it is an `int` or a numeric string. Otherwise keep the
4.4 behavior (`GsUsb.find(bus=None, address=None)`), and raise `CanInitializationError` for anything
else. Regression test: `test_release_compat.py::test_gs_usb_open_with_channel_name_only`.

### 🟢 Low

- **5** · gs_usb: a bus that failed to open is reported as "not properly shut down", and its
  shutdown skips python-can's own clean-up. [can/interfaces/gs_usb.py:36](../can/interfaces/gs_usb.py#L36),
  [:164](../can/interfaces/gs_usb.py#L164), `aeff58dc`.
  - **Evidence:** *count / recorded exception* from `test_gs_usb_no_device_fails_cleanly`
    ([base](evidence/base/test_gs_usb_no_device_fails_cleanly.appmap.json),
    [head](evidence/head/test_gs_usb_no_device_fails_cleanly.appmap.json), events 27 and 33). Also
    the existing suite test `test_interface.py::test_interface_calls_parent_shutdown[gs_usb]`
    ([base](evidence/base/test_interface_calls_parent_shutdown_gs_usb.appmap.json),
    [head](evidence/head/test_interface_calls_parent_shutdown_gs_usb.appmap.json)), which passes on
    base and fails on head.
  - **What is off:** `__init__` now sets `_is_shutdown = False` before it has found a device. When no
    adapter is plugged in, the half-built bus is "shut down" twice during garbage collection. On head
    the recording shows `2x GsUsbBus#shutdown  !! AttributeError: 'GsUsbBus' object has no attribute
    'gs_usb'`, and the log says "GsUsbBus was not properly shut down" twice; base shows neither. The
    new early return in `shutdown()` also skips `BusABC.shutdown` when `__init__` did not run.
  - **Why CI misses it:** the tox test environment does not install `gs_usb`, so that suite test is
    skipped.
  - **Fix:** set `_is_shutdown = False` only after the adapter is open, and install `gs-usb` in the
    tox test environment.
- **6** · Running python-can from a source tree that is not pip-installed breaks `can.viewer` and
  `can.__version__`. [can/\_\_init\_\_.py:128](../can/__init__.py#L128), `78e4f81f`.
  - **Evidence:** *failing test*, `test_version_without_installed_distribution`: passes on base,
    fails on head, also without the recorder. There is no recording because the agent does not
    re-instrument a re-imported package.
  - **What is off:** when `importlib.metadata` finds no `python-can` distribution (a vendored copy,
    or a checkout on `PYTHONPATH`), `can.__version__` is never assigned, and
    `from can import __version__` in `can/viewer.py` raises `ImportError`.
  - **Fix:** fall back to a placeholder such as `"0.0.0+unknown"`, or have setuptools_scm write a
    `_version.py`.
- **7** · `timing=None` no longer means "build the bit timing from `f_clock`, `brp`, …".
  [can/util.py:247](../can/util.py#L247), `2c90f9f8`, whose title ("improve TestBusConfig") suggests
  a test-only change.
  - **Evidence:** *recorded value / absence with control*, `test_config_builds_bit_timing_when_timing_is_none`
    ([base](evidence/base/test_config_builds_bit_timing_when_timing_is_none.appmap.json),
    [head](evidence/head/test_config_builds_bit_timing_when_timing_is_none.appmap.json), event 12).
    `_create_bus_config` returns `'timing': can.BitTiming(f_clock=8000000, brp=1, …)` on base and
    `'timing': None` on head. On head, this test never calls `_dict2timing`; the control
    `test_config_builds_bit_timing_from_parameters`
    ([recording](evidence/head/test_config_builds_bit_timing_from_parameters.appmap.json)) does.
  - **What is off:** a caller that passes an optional `timing=None` through now silently opens the bus
    with the default bitrate instead of the timing it gave. The structural compare reports no change
    here, because only a value differs.
  - **Fix:** go back to `config.get("timing") is None`.
- **8** · (existing, `v4.4.2`) gs_usb `send()` pads the caller's message to 8 data bytes.
  [can/interfaces/gs_usb.py:107](../can/interfaces/gs_usb.py#L107).
  - **Evidence:** *failing test*, `test_gs_usb_send_leaves_message_unchanged`
    ([recording](evidence/head/test_gs_usb_send_leaves_message_unchanged.appmap.json)); fails on
    both revisions.
  - **What is off:** after `bus.send(msg)` with 2 data bytes, `msg.data` is `01 02 00 00 00 00 00 00`
    while `msg.dlc` stays 2, so a message that is logged or sent again afterwards has changed.
  - **Fix:** pad a copy (`frame.data = list(msg.data) + [0] * …`).
- **9** · (existing, `v4.4.2`) the CLI's inverted filter `--filter 200~7F0` throws away the mask.
  [can/logger.py:138](../can/logger.py#L138); unchanged since 2021, moved into `_CanFilterAction`
  in `b552f1dd`.
  - **Evidence:** *failing test*, `test_logger_cli_inverted_filter_keeps_mask`
    ([recording](evidence/head/test_logger_cli_inverted_filter_keeps_mask.appmap.json)); fails on
    both revisions.
  - **What is off:** the bus receives `can_mask=0` instead of `0x7F0`, because the code computes
    `int(mask, 16) & 0x20000000`. `--help` says this filter "matches when received_id & mask !=
    can_id & mask", but with a zero mask it compares no bits at all.
  - **Fix:** `can_mask = int(parts[1], 16)`, and keep `| 0x20000000` (CAN_INV_FILTER) on the id only.

## Checks performed

| Check | Result | Note |
| --- | --- | --- |
| Recorded behavior compared | ⚠️ 6 tests pass on `v4.4.2` and fail on `main` → #1, #4, #5 (two tests), #6, #7 | 485 recordings exist on both sides; compare was run on each differing test. `countdiff` over the suite shows no drift beyond the new `_dict2timing` helper and the CLI parser refactoring. |
| Behavior changed in code the range did not mean to change | ⚠️ → #1, #7 | #1: a shared base-class hook changed how it calls every plugin. #7: a behavior change under a test-only commit title. |
| Checks the code should make but does not | ⚠️ → #3, #5 | stop/modify on a kernel task that was never started; shutdown state set before the device is open |
| Tests and recordings for the new behavior | ❌ 3 gaps before this analysis (detail ↓) | The existing suite ran 21 of the 44 changed functions. With the new tests, 24 recordable ones run, plus six dunder methods the agent cannot record. |
| Database queries | — not applicable | python-can makes no SQL calls |
| HTTP responses | — not applicable | no HTTP in range; the only network peer that changed (socketcand) was not run |
| Exceptions | ⚠️ → #1, #3, #4, #5 | `appmap query find exceptions`: every new exception class in the recordings belongs to a finding |
| Repetition without I/O | ✅ none in changed code | The one hot loop (`PcanBus#_recv_internal`, 2,108 calls) is in an existing test that patches `select` to return immediately. |
| Intended changes confirmed by a recording | ✅ | PCAN keeps receiving after `PCAN_ERROR_ILLDATA` (base raises; head delivers the next frame). `can_logger -c 1` opens gs_usb adapter 1. SocketCAN deferred start sends `TX_SETUP` with `count=30` at `start()`. Deferred start with no duration sends nothing before `start()`. Message text, ASC, the TRC header, logger/viewer `--filter` and extra arguments, and the asyncio notifier are identical on both revisions. |

## What the recordings showed

| # | Evidence | Found by the recording, or confirmed by it |
| --- | --- | --- |
| 1 | base/head difference | confirmed: the positional call is visible in the diff; the recording shows `autostart` arriving as `modifier_callback=True` and the 11 sends that disappear |
| 2 | count | confirmed: the source sets `end_time` in `__init__`; the recording shows `_run` returning with 0 sends, and the recorded `count=30` shows that SocketCAN behaves the other way |
| 3 | recorded exception | confirmed: found by reading `_tx_setup`; the shutdown path is source only |
| 4 | base/head difference | confirmed: `index = channel` is visible in the diff; the recordings show `find` on base and a `TypeError` after `scan` on head |
| 5 | count, base/head difference | found: the two `GsUsbBus#shutdown` calls with `AttributeError`, and the suite test that fails only once `gs_usb` is installed, came from running the code |
| 6 | failing test | — (no recording possible; found by reading the diff) |
| 7 | recorded value | confirmed: the recorded `'timing': None` vs `can.BitTiming(…)`; the structural compare alone reported no change |
| 8 | failing test | — (found while writing the fake adapter) |
| 9 | failing test | — (found while writing the CLI test) |

6 of the 9 findings rest on recorded evidence: 1 was found by the recordings and 5 were confirmed
by them. The other 3 come from failing tests written for the analysis.

<details>
<summary><b>Review detail</b> — features, coverage, drift, tooling</summary>

### Feature List

1. **Deferred periodic sending** — `send_periodic(..., autostart=False)` creates a task that starts on `task.start()` (all built-in schedulers).
2. **Windows timer refactor** — pywin32 access moved into `_Pywin32`; periods under 1 ms are rejected when pywin32 is used (not run: Linux).
3. **Modifier callback outside the send lock** — a slow `modifier_callback` no longer blocks other tasks' sends.
4. **gs_usb by number** — `channel` is the adapter index when `index`/`bus`/`address` are absent; default bitrate 500 kbit/s; the adapter is re-initialised on shutdown.
5. **PCAN invalid FD frame** — `PCAN_ERROR_ILLDATA` from `ReadFD` is ignored instead of raising.
6. **CLI filters** — `--filter` is parsed by an argparse action and passed as `can_filters` only when given; `_parse_additional_config` accepts digits in option names; `can.viewer.parse_args` is renamed `_parse_viewer_args`.
7. **Package version from metadata** — `can.__version__` comes from `importlib.metadata` (setuptools_scm).
8. **Bit-timing config helper** — `_dict2timing` extracted from `_create_bus_config`.
9. **Faster formatting** — `Message.__str__` and `ASCWriter` use `bytes.hex(" ")`; the TRC writer uses timezone-aware datetimes; the ASC reader skips "Start of measurement".
10. **Driver fixes** — Kvaser channel info returned as a dict, NI-CAN error message, socketcand error text, usb2can import.

### Coverage Matrix

| Feature | Covered by | Status |
| --- | --- | --- |
| Deferred periodic sending, thread-based | `test_cyclic_autostart.py` (new); suite: `simplecyclic_test.py` (autostart=True only) | ✅ → #2 |
| Deferred periodic sending, SocketCAN kernel | `test_bcm_task_*` (new, fake BCM socket); suite: none (needs vcan) | ✅ → #3 |
| Deferred periodic sending, IXXAT | — (needs the IXXAT VCI library) | ❌ uncovered |
| Plugins overriding `_send_periodic_internal` | `test_send_periodic_on_legacy_plugin_interface` (new) | ✅ → #1 |
| Modifier callback outside the lock | `test_modifier_callback_error_with_on_error_keeps_sending` (new), `simplecyclic_test.py` | ✅ |
| gs_usb by number / by name / no device / send | `test_gs_usb_*` (new, fake adapter); suite: `test_interface.py[gs_usb]`, only when `gs_usb` is installed | ✅ → #4, #5, #8 |
| PCAN `ILLDATA` | `test_pcan_recv_after_illegal_data_report` (new) | ✅ |
| CLI filters and extra arguments | `test_logger.py`, `test_viewer.py`, `test_logger_cli_*` and `test_viewer_cli_filters` (new) | ✅ → #9 |
| Version from metadata | `test_version_without_installed_distribution` (new) | ✅ → #6 |
| Bit-timing config | `test_util.py`, `test_config_builds_*` (new) | ✅ → #7 |
| Message text, ASC, TRC | `logformats_test.py`, `test_message_class.py`, `test_message_str_data_field`, `test_asc_writer_data_field`, `test_trc_v21_header_start_time` (new) | ✅ |
| Windows timers (`_Pywin32`) | — (Windows only) | — |
| Kvaser `__init__` channel info, NI-CAN, socketcand, usb2can | `test_kvaser.py` covers `_detect_available_configs`; the rest needs vendor libraries | — |

To close the IXXAT gap: write a test with the VCI library mocked (as `test_interface_ixxat.py` does)
that calls `send_periodic(..., autostart=False)`, then `stop()` and `start()`.

### Suggested Labels

- **`job.create`** — [can/bus.py:212](../can/bus.py#L212) `BusABC.send_periodic` creates a background sender; a label makes changes to it stand out in later reviews.
- **`job.perform`** — [can/broadcastmanager.py:349](../can/broadcastmanager.py#L349) `ThreadBasedCyclicSendTask._run` is the background loop itself.
- **`job.cancel`** — [can/bus.py:348](../can/bus.py#L348) `BusABC.stop_all_periodic_tasks`.

### Behavioral Drift

Intended drift:
- The CLI tests moved `_create_base_argument_parser`, `_append_filter_argument` and
  `_parse_additional_config` from `main` into `_parse_logger_args`.
- `_create_bus_config` now calls `_dict2timing` (+150 calls across 138 tests).
- gs_usb opens the adapter with `scan` instead of `find`, and re-initialises it on shutdown.
- PCAN's `recv` loops past an `ILLDATA` read instead of raising.

Everything else in the suite held still. `countdiff` over the 485 recordings present on both sides
shows no other function whose call count changed, apart from timing-dependent loops in the
virtual-bus and PCAN polling tests. Unintended drift: #1 (shared hook) and #7 (value only).

### About the tooling

- **Dunder methods are not recorded.** The Python agent records no `__init__`, `__str__`,
  `__iter__` or `__call__`. As a result `ThreadBasedCyclicSendTask.__init__`, `GsUsbBus.__init__`,
  `CyclicSendTask.__init__`, `Message.__str__`, `ASCReader.__iter__` and `_CanFilterAction.__call__`
  show as ❌ in `analyze.mjs coverage` even though the tests run them. Evidence for those comes from
  the functions they call, or from failing tests.
- **Recorder side effects on the existing suite.** Under the recorder,
  `test_bus.py::test_bus_attempts_self_cleanup` fails because the bus is not garbage-collected while
  being recorded. Three polling tests time out: `test_pcan.py::test_recv_no_message`,
  `test_kvaser.py::test_recv_no_message`, and, before `bit_timing` was excluded, two
  `test_bit_timing.py` searches. All of them pass without the recorder, and none is a finding.
- **Excluded from recording** (see `appmap.yml`): `VirtualBus._check_if_open`, `can.bit_timing`,
  `dlc2len`/`len2dlc`, `Message._check`/`equals`, and three test doubles. Five recordings of
  data-heavy existing tests (ThreadSafeBus concurrency, a large ASC file) are still over 1 MiB.
- **Environment.** The container has no IPv6 multicast, so the 14 `BasicTestUdpMulticastBusIPv6`
  tests fail on both revisions, with and without the recorder; these are existing environment
  failures. `gs_usb` was installed after the first plain run so the gs_usb code could be run.

</details>

## How this review was invoked

- **Request:** "Please run a full AppMap runtime analysis, using the appmap-analyze skill, of the
  python-can checkout … Scope: everything that changed on `main` (checked out, HEAD a39e63ea) since
  the `v4.4.2` release tag, i.e. a pre-release audit of what is going into the next release."
- **Record (each side):** `APPMAP_DISPLAY_PARAMS=true appmap-python pytest -o addopts="--timeout=300" -rA -q -p no:cacheprovider [--continue-on-collection-errors]`.
  For the base side the source was swapped with `git restore --source=v4.4.2 --staged --worktree -- can`.
  The recordings are kept in `tmp/analysis/{base,head}` and are not committed.
- **Compare (per differing test):** `node /root/.claude/skills/appmap-review/assets/review.mjs compare --base-appmap tmp/analysis/base/pytest/<test>.appmap.json --head-appmap tmp/analysis/head/pytest/<test>.appmap.json --name <test> --base v4.4.2 --head HEAD --workspace tmp/analysis/compare/<test>`
- **Run in:** `/home/user/work/python-can`
- **Evidence:** [`evidence/`](evidence/), the recordings cited above, with `base/` and `head/` per revision.
  The `tree` commands above are `node /root/.claude/skills/appmap-analyze/assets/analyze.mjs tree …`, run from `appmap-analysis/`.
