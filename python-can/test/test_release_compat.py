"""
Behavior that python-can 4.4.2 users rely on, checked against the next release.

Every test here uses only API that exists in both 4.4.2 and the development
branch, so the file runs unchanged on either revision. Each test asserts the
behavior a caller should get; a test that fails on one revision and passes on
the other marks a change in behavior between them.
"""

import argparse
import asyncio
import importlib
import importlib.metadata
import importlib.util
import logging
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest

import can
import can.logger
import can.util

from .fake_peers import FakeGsUsb, LegacyPluginBus

needs_gs_usb = pytest.mark.skipif(
    importlib.util.find_spec("gs_usb") is None, reason="gs_usb is not installed"
)


@pytest.fixture
def thread_errors():
    """Collect exceptions raised in background threads."""
    errors = []
    previous = threading.excepthook
    threading.excepthook = lambda args: errors.append(args.exc_value)
    yield errors
    threading.excepthook = previous


# --------------------------------------------------------------------------
# Periodic sending through BusABC.send_periodic
# --------------------------------------------------------------------------
def test_send_periodic_on_builtin_interface(thread_errors):
    """Control: the default thread-based task of a built-in interface."""
    msg = can.Message(arbitration_id=0x123, data=[1, 2, 3])
    with can.Bus(interface="virtual", channel="compat_ctrl") as tx, can.Bus(
        interface="virtual", channel="compat_ctrl"
    ) as rx:
        task = tx.send_periodic(msg, 0.01)
        time.sleep(0.1)
        task.stop()
        received = 0
        while rx.recv(0) is not None:
            received += 1
    assert received >= 3
    assert thread_errors == []


def test_send_periodic_on_legacy_plugin_interface(thread_errors):
    """An interface plugin written for 4.4 that implements its own periodic task.

    ``send_periodic(msg, period)`` without a modifier callback must send the
    message periodically, as it did in 4.4.
    """
    msg = can.Message(arbitration_id=0x321, data=[4, 5, 6])
    bus = LegacyPluginBus()
    try:
        task = bus.send_periodic(msg, 0.01)
        time.sleep(0.1)
        task.stop()
    finally:
        bus.shutdown()
    assert thread_errors == []
    assert len(bus.sent) >= 3


def test_modifier_callback_error_with_on_error_keeps_sending(thread_errors):
    """A failing modifier callback is reported to on_error; True keeps the task alive."""
    from can.broadcastmanager import ThreadBasedCyclicSendTask

    calls = []

    def modifier(m):
        calls.append(m)
        if len(calls) == 2:
            raise RuntimeError("modifier failed once")

    errors = []
    with can.Bus(interface="virtual", channel="compat_mod") as bus:
        task = ThreadBasedCyclicSendTask(
            bus=bus,
            lock=threading.Lock(),
            messages=can.Message(arbitration_id=0x55, data=[0]),
            period=0.01,
            on_error=lambda exc: errors.append(exc) or True,
            modifier_callback=modifier,
        )
        time.sleep(0.1)
        task.stop()
    assert len(errors) == 1
    assert len(calls) >= 4
    assert thread_errors == []


# --------------------------------------------------------------------------
# gs_usb
# --------------------------------------------------------------------------
@pytest.fixture
def gs_usb_devices(monkeypatch):
    import can.interfaces.gs_usb as gs_usb_module

    devices = [FakeGsUsb("A", bus=1, address=4), FakeGsUsb("B", bus=1, address=5)]
    monkeypatch.setattr(FakeGsUsb, "plugged", devices)
    monkeypatch.setattr(gs_usb_module, "GsUsb", FakeGsUsb)
    return devices


@needs_gs_usb
def test_gs_usb_open_with_channel_name_only(gs_usb_devices):
    """4.4 usage: a channel name and no index/bus/address opens the first adapter."""
    bus = can.Bus(interface="gs_usb", channel="candleLight", bitrate=250000)
    try:
        assert bus.gs_usb is gs_usb_devices[0]
        assert gs_usb_devices[0].started
    finally:
        bus.shutdown()


@needs_gs_usb
def test_gs_usb_open_from_command_line_channel(gs_usb_devices, monkeypatch):
    """``can_logger -i gs_usb -c 1 -b 250000`` opens the second adapter."""
    opened = []
    real_bus = can.logger.Bus

    def spy_bus(*args, **kwargs):
        bus = real_bus(*args, **kwargs)
        opened.append(bus)
        return bus

    class _Stop(Exception):
        pass

    monkeypatch.setattr(can.logger, "Bus", spy_bus)
    monkeypatch.setattr(can.logger, "Logger", mock.Mock(side_effect=_Stop))
    monkeypatch.setattr(
        sys, "argv", ["can_logger", "-i", "gs_usb", "-c", "1", "-b", "250000"]
    )
    try:
        with pytest.raises(_Stop):
            can.logger.main()
        assert len(opened) == 1
        assert opened[0].gs_usb is gs_usb_devices[1]
    finally:
        for bus in opened:
            bus.shutdown()


@needs_gs_usb
def test_gs_usb_no_device_fails_cleanly(gs_usb_devices, monkeypatch, caplog):
    """No adapter plugged in: a CanInitializationError, and nothing else.

    A bus that was never opened must not be reported as "not properly shut
    down", and its garbage collection must not raise.
    """
    monkeypatch.setattr(FakeGsUsb, "plugged", [])
    unraisable = []
    monkeypatch.setattr(sys, "unraisablehook", unraisable.append)

    with caplog.at_level(logging.WARNING, logger="can"):
        with pytest.raises(can.CanInitializationError):
            can.Bus(interface="gs_usb", channel="candleLight", index=0, bitrate=250000)
        import gc

        gc.collect()

    assert [r.getMessage() for r in caplog.records] == []
    assert unraisable == []


@needs_gs_usb
def test_gs_usb_send_leaves_message_unchanged(gs_usb_devices):
    """Sending must not change the caller's message (data length stays 2)."""
    bus = can.Bus(interface="gs_usb", channel="candleLight", index=0, bitrate=250000)
    try:
        msg = can.Message(arbitration_id=0x10, data=[1, 2], is_extended_id=False)
        bus.send(msg)
        assert len(gs_usb_devices[0].sent) == 1
        assert msg.dlc == 2
        assert bytes(msg.data) == b"\x01\x02"
    finally:
        bus.shutdown()


# --------------------------------------------------------------------------
# Command line filters
# --------------------------------------------------------------------------
def _run_cli(module, argv, monkeypatch):
    """Run a CLI's main() up to opening the bus and return Bus()'s kwargs."""
    captured = {}

    class _Stop(Exception):
        pass

    def fake_bus(channel, **kwargs):
        captured["channel"] = channel
        captured.update(kwargs)
        raise _Stop

    monkeypatch.setattr(can.logger, "Bus", fake_bus)
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(_Stop):
        module.main()
    return captured


def test_logger_cli_filters(monkeypatch):
    kwargs = _run_cli(
        can.logger,
        ["can_logger", "-i", "virtual", "--filter", "100:7FC", "200:7F0"],
        monkeypatch,
    )
    assert kwargs["can_filters"] == [
        {"can_id": 0x100, "can_mask": 0x7FC},
        {"can_id": 0x200, "can_mask": 0x7F0},
    ]


def test_logger_cli_inverted_filter_keeps_mask(monkeypatch):
    """``200~7F0``: "matches when received_id & 0x7F0 != 0x200 & 0x7F0" (--help).

    The id carries the inverse-filter flag; the mask must still be 0x7F0.
    """
    kwargs = _run_cli(
        can.logger, ["can_logger", "-i", "virtual", "--filter", "200~7F0"], monkeypatch
    )
    assert kwargs["can_filters"] == [{"can_id": 0x200 | 0x20000000, "can_mask": 0x7F0}]


def test_viewer_cli_filters(monkeypatch):
    import can.viewer

    kwargs = _run_cli(
        can.viewer,
        ["can.viewer", "-i", "virtual", "--filter", "100:7FC"],
        monkeypatch,
    )
    assert kwargs["can_filters"] == [{"can_id": 0x100, "can_mask": 0x7FC}]


def test_logger_cli_extra_args(monkeypatch):
    kwargs = _run_cli(
        can.logger,
        ["can_logger", "-i", "virtual", "--app-name=CANalyzer", "--rx-queue-size=4"],
        monkeypatch,
    )
    assert kwargs["app_name"] == "CANalyzer"
    assert kwargs["rx_queue_size"] == 4


# --------------------------------------------------------------------------
# Bus configuration
# --------------------------------------------------------------------------
TIMING_KEYS = {
    "f_clock": 8_000_000,
    "brp": 1,
    "tseg1": 5,
    "tseg2": 2,
    "sjw": 1,
    "nof_samples": 1,
}


def test_config_builds_bit_timing_from_parameters():
    config = can.util.load_config(config={"interface": "virtual", **TIMING_KEYS})
    assert isinstance(config["timing"], can.BitTiming)


def test_config_builds_bit_timing_when_timing_is_none():
    """``timing=None`` means "not given", as in every interface's signature."""
    config = can.util.load_config(
        config={"interface": "virtual", "timing": None, **TIMING_KEYS}
    )
    assert isinstance(config["timing"], can.BitTiming)


# --------------------------------------------------------------------------
# Package metadata
# --------------------------------------------------------------------------
def test_version_without_installed_distribution(monkeypatch):
    """Running from a source tree that is not pip-installed (PYTHONPATH, vendored copy).

    ``can.__version__`` must still be a string and ``can.viewer`` must import.
    """

    def no_distribution(name):
        raise importlib.metadata.PackageNotFoundError(name)

    saved = {k: v for k, v in sys.modules.items() if k == "can" or k.startswith("can.")}
    for k in saved:
        del sys.modules[k]
    monkeypatch.setattr(importlib.metadata, "version", no_distribution)
    try:
        fresh_can = importlib.import_module("can")
        assert isinstance(getattr(fresh_can, "__version__", None), str)
        importlib.import_module("can.viewer")
    finally:
        for k in [k for k in sys.modules if k == "can" or k.startswith("can.")]:
            del sys.modules[k]
        sys.modules.update(saved)


# --------------------------------------------------------------------------
# Formatting that 4.4 users parse
# --------------------------------------------------------------------------
def _format_data_44(data, dlc):
    return " ".join(f"{b:02x}" for b in data[: min(dlc, len(data))])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"arbitration_id": 0x1, "data": [0xDE, 0xAD, 0xBE, 0xEF]},
        {"arbitration_id": 0x1, "data": []},
        {"arbitration_id": 0x1, "dlc": 2, "data": [1, 2, 3, 4], "check": False},
        {"arbitration_id": 0x1, "is_remote_frame": True, "dlc": 3},
        {"arbitration_id": 0x1FFFFFFF, "is_fd": True, "data": list(range(64))},
    ],
)
def test_message_str_data_field(kwargs):
    """The data column is 24 characters wide, so the channel column lines up."""
    msg = can.Message(channel="can0", **kwargs)
    data = _format_data_44(msg.data, msg.dlc)
    assert f"DL: {msg.dlc:2d}    {data.ljust(24)}    Channel: can0" in str(msg)


def test_asc_writer_data_field(tmp_path):
    path = tmp_path / "out.asc"
    msgs = [
        can.Message(timestamp=1.0, arbitration_id=0x123, data=bytes([0xA, 0xB, 0xFF])),
        can.Message(timestamp=1.1, arbitration_id=0x124, is_remote_frame=True, dlc=4),
        can.Message(
            timestamp=1.2, arbitration_id=0x125, is_fd=True, data=bytes(range(12))
        ),
    ]
    with can.ASCWriter(path) as writer:
        for m in msgs:
            writer.on_message_received(m)
    text = path.read_text()
    assert "123x            Rx   d 3 0A 0B FF" in text
    assert "124x            Rx   r 4" in text
    assert " ".join(f"{b:02X}" for b in range(12)) in text
    assert [m.data for m in can.ASCReader(path)][0] == bytearray([0xA, 0xB, 0xFF])


def test_trc_v21_header_start_time(tmp_path):
    path = tmp_path / "out.trc"
    ts = datetime(2024, 7, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    with can.TRCWriter(path) as writer:
        writer.on_message_received(
            can.Message(timestamp=ts, arbitration_id=0x1, data=[1])
        )
    header = [
        line for line in path.read_text().splitlines() if line.startswith(";$STARTTIME")
    ][0]
    days = float(header.split("=")[1])
    expected = (
        datetime(2024, 7, 1, 12, 0, 0) - datetime(1899, 12, 30)
    ) / timedelta(days=1)
    assert days == pytest.approx(expected, abs=1e-6)


# --------------------------------------------------------------------------
# Notifier with an asyncio loop
# --------------------------------------------------------------------------
def test_notifier_with_asyncio_loop():
    async def scenario():
        with can.Bus(interface="virtual", channel="compat_async") as rx, can.Bus(
            interface="virtual", channel="compat_async"
        ) as tx:
            reader = can.AsyncBufferedReader()
            notifier = can.Notifier(rx, [reader], timeout=0.05, loop=asyncio.get_running_loop())
            try:
                tx.send(can.Message(arbitration_id=0x77, data=[7]))
                msg = await asyncio.wait_for(reader.get_message(), 2.0)
            finally:
                notifier.stop()
            return msg

    msg = asyncio.run(scenario())
    assert msg.arbitration_id == 0x77


# --------------------------------------------------------------------------
# PCAN: an invalid frame on the bus (PCAN_ERROR_ILLDATA)
# --------------------------------------------------------------------------
def test_pcan_recv_after_illegal_data_report():
    """PCAN reports ILLDATA for an invalid CAN FD frame; the next frame is still delivered."""
    import ctypes

    from can.interfaces.pcan import basic

    data = (ctypes.c_ubyte * 64)(*range(64))
    good = basic.TPCANMsgFD(
        ID=0x42, DLC=8, MSGTYPE=basic.PCAN_MESSAGE_FD.value, DATA=data
    )
    reads = iter(
        [
            (basic.PCAN_ERROR_ILLDATA, basic.TPCANMsgFD(), basic.TPCANTimestampFD()),
            (basic.PCAN_ERROR_OK, good, basic.TPCANTimestampFD()),
        ]
    )

    with mock.patch("can.interfaces.pcan.pcan.PCANBasic", spec=True) as pcan_basic:
        dev = pcan_basic.return_value
        dev.InitializeFD.return_value = basic.PCAN_ERROR_OK
        dev.SetValue.return_value = basic.PCAN_ERROR_OK
        dev.GetValue.side_effect = lambda ch, p: (
            (basic.PCAN_ERROR_OK, b"4.2")
            if p == basic.PCAN_API_VERSION
            else (basic.PCAN_ERROR_OK, 0)
        )
        dev.ReadFD.side_effect = lambda handle: next(reads)
        dev.GetErrorText.return_value = (basic.PCAN_ERROR_OK, b"illegal data")
        bus = can.Bus(interface="pcan", fd=True, f_clock=80_000_000, nom_brp=1,
                      nom_tseg1=129, nom_tseg2=30, nom_sjw=1, data_brp=1,
                      data_tseg1=9, data_tseg2=6, data_sjw=1)
        try:
            msg = bus.recv(timeout=1.0)
        finally:
            bus.shutdown()
    assert msg is not None and msg.arbitration_id == 0x42
