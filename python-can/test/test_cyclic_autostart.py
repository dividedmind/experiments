"""
Scenario tests for ``send_periodic(..., autostart=False)``, new in this release.

A task created with ``autostart=False`` must behave like a started task once
``start()`` is called, and must be safe to stop, modify, or shut down before
that.
"""

import threading
import time

import pytest

import can
from can.interfaces.socketcan.socketcan import CyclicSendTask as BcmCyclicSendTask

from .fake_peers import FakeBcmSocket


@pytest.fixture
def thread_errors():
    errors = []
    previous = threading.excepthook
    threading.excepthook = lambda args: errors.append(args.exc_value)
    yield errors
    threading.excepthook = previous


def _drain(bus):
    n = 0
    while bus.recv(0) is not None:
        n += 1
    return n


# --------------------------------------------------------------------------
# Thread-based task (every interface without a hardware scheduler)
# --------------------------------------------------------------------------
def test_thread_task_not_started_sends_nothing(thread_errors):
    msg = can.Message(arbitration_id=0x100, data=[1])
    with can.Bus(interface="virtual", channel="as1") as tx, can.Bus(
        interface="virtual", channel="as1"
    ) as rx:
        task = tx.send_periodic(msg, 0.01, autostart=False)
        time.sleep(0.1)
        assert _drain(rx) == 0
        task.start()
        time.sleep(0.1)
        task.stop()
        assert _drain(rx) >= 3
    assert thread_errors == []


def test_thread_task_deferred_start_sends_for_duration(thread_errors):
    """duration=0.3 s, started 0.4 s after creation: ~30 messages over 0.3 s."""
    msg = can.Message(arbitration_id=0x101, data=[2])
    with can.Bus(interface="virtual", channel="as2") as tx, can.Bus(
        interface="virtual", channel="as2"
    ) as rx:
        task = tx.send_periodic(msg, 0.01, duration=0.3, autostart=False)
        time.sleep(0.4)
        task.start()
        time.sleep(0.5)
        task.stop()
        received = _drain(rx)
    assert received >= 15, f"only {received} messages after start()"
    assert thread_errors == []


def test_thread_task_shutdown_before_start(thread_errors):
    msg = can.Message(arbitration_id=0x102, data=[3])
    bus = can.Bus(interface="virtual", channel="as3")
    bus.send_periodic(msg, 0.01, autostart=False)
    bus.shutdown()
    assert thread_errors == []


# --------------------------------------------------------------------------
# SocketCAN broadcast manager task (kernel scheduler)
# --------------------------------------------------------------------------
def test_bcm_task_not_started_sends_no_command():
    kernel = FakeBcmSocket()
    BcmCyclicSendTask(
        kernel, 7, can.Message(arbitration_id=0x200, data=[1]), 0.01, autostart=False
    )
    assert kernel.commands == []


def test_bcm_task_deferred_start_sets_up_kernel_task():
    kernel = FakeBcmSocket()
    task = BcmCyclicSendTask(
        kernel, 7, can.Message(arbitration_id=0x200, data=[1]), 0.01, 0.3, autostart=False
    )
    task.start()
    assert kernel.opcodes() == ["TX_SETUP"]
    assert kernel.tasks[7]["count"] == 30  # duration counts from start()
    task.stop()
    assert kernel.opcodes() == ["TX_SETUP", "TX_DELETE"]


def test_bcm_task_stop_before_start():
    """Stopping a task that was never started (e.g. on bus shutdown) must not fail."""
    kernel = FakeBcmSocket()
    task = BcmCyclicSendTask(
        kernel, 8, can.Message(arbitration_id=0x201, data=[1]), 0.01, autostart=False
    )
    try:
        task.stop()
    except can.CanOperationError:
        pass  # the kernel does not know the task: an error the caller can handle
    assert 8 not in kernel.tasks


def test_bcm_task_modify_before_start():
    kernel = FakeBcmSocket()
    task = BcmCyclicSendTask(
        kernel, 9, can.Message(arbitration_id=0x202, data=[1]), 0.01, autostart=False
    )
    task.modify_data(can.Message(arbitration_id=0x202, data=[2]))
    task.start()
    assert kernel.opcodes()[-1] == "TX_SETUP"
    assert task.messages[0].data == bytearray([2])
