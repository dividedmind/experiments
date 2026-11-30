"""
In-process fakes of the peers python-can talks to, for scenario tests that
cannot use real hardware.

* :class:`FakeBcmSocket` stands in for a Linux SocketCAN broadcast-manager
  (BCM) socket. It decodes every command with python-can's own
  :data:`~can.interfaces.socketcan.socketcan.BcmMsgHead` structure and answers
  the way the kernel does: ``EINVAL`` for ``TX_READ`` or ``TX_DELETE`` on a
  task the kernel does not know.
* :class:`FakeGsUsb` stands in for ``gs_usb.gs_usb.GsUsb`` (candleLight and
  compatible adapters). Its class-level registry plays the USB bus: ``scan``
  lists the plugged-in devices, ``find`` picks one by bus/address.
* :class:`LegacyPluginBus` is a third-party interface written against the
  python-can 4.4 plugin API: it overrides ``_send_periodic_internal`` with the
  signature documented in 4.4.

The fakes only depend on APIs that exist in python-can 4.4.2 and in the
current development branch, so tests using them run unchanged on both.
"""

import ctypes
import errno
import threading
from typing import Dict, List, Optional, Sequence, Union

import can
from can.broadcastmanager import ThreadBasedCyclicSendTask


# --------------------------------------------------------------------------
# SocketCAN broadcast manager
# --------------------------------------------------------------------------
class FakeBcmSocket:
    """A BCM socket backed by an in-memory model of the kernel's task table."""

    def __init__(self) -> None:
        from can.interfaces.socketcan import constants
        from can.interfaces.socketcan.socketcan import BcmMsgHead

        self._head = BcmMsgHead
        self._c = constants
        self.tasks: Dict[int, dict] = {}
        self.commands: List[dict] = []

    def _decode(self, data: bytes) -> dict:
        size = ctypes.sizeof(self._head)
        head = self._head.from_buffer_copy(bytes(data[:size]))
        names = {
            self._c.CAN_BCM_TX_SETUP: "TX_SETUP",
            self._c.CAN_BCM_TX_DELETE: "TX_DELETE",
            self._c.CAN_BCM_TX_READ: "TX_READ",
        }
        return {
            "opcode": names.get(head.opcode, head.opcode),
            "task_id": head.can_id,
            "count": head.count,
            "ival1": head.ival1_tv_sec + head.ival1_tv_usec / 1e6,
            "ival2": head.ival2_tv_sec + head.ival2_tv_usec / 1e6,
            "nframes": head.nframes,
        }

    def send(self, data: bytes) -> int:
        cmd = self._decode(data)
        self.commands.append(cmd)
        task_id = cmd["task_id"]
        if cmd["opcode"] == "TX_SETUP":
            self.tasks[task_id] = cmd
        elif cmd["opcode"] in ("TX_READ", "TX_DELETE"):
            if task_id not in self.tasks:
                raise OSError(errno.EINVAL, "Invalid argument")
            if cmd["opcode"] == "TX_DELETE":
                del self.tasks[task_id]
        return len(data)

    def opcodes(self) -> List[str]:
        return [c["opcode"] for c in self.commands]


# --------------------------------------------------------------------------
# gs_usb
# --------------------------------------------------------------------------
class _Capability:
    fclk_can = 48_000_000


class FakeGsUsb:
    """Fake of ``gs_usb.gs_usb.GsUsb``; the class attribute ``plugged`` is the USB bus."""

    plugged: List["FakeGsUsb"] = []

    def __init__(self, serial: str, bus: int, address: int) -> None:
        self.serial = serial
        self.bus = bus
        self.address = address
        self.device_capability = _Capability()
        self.started = False
        self.history: List[str] = []
        self.sent: List[object] = []

    def __repr__(self) -> str:
        return f"FakeGsUsb({self.serial!r}, bus={self.bus}, address={self.address})"

    # -- library API used by can.interfaces.gs_usb -------------------------
    @classmethod
    def scan(cls) -> List["FakeGsUsb"]:
        return list(cls.plugged)

    @classmethod
    def find(cls, bus: Optional[int], address: Optional[int]) -> Optional["FakeGsUsb"]:
        for dev in cls.plugged:
            if (bus is None or dev.bus == bus) and (
                address is None or dev.address == address
            ):
                return dev
        return None

    def set_timing(self, **kwargs) -> None:
        self.history.append("set_timing")

    def set_bitrate(self, bitrate: int) -> bool:
        self.history.append(f"set_bitrate({bitrate})")
        return True

    def start(self, flags: int = 0) -> None:
        self.started = True
        self.history.append("start")

    def stop(self) -> None:
        self.started = False
        self.history.append("stop")

    def send(self, frame) -> bool:
        self.sent.append(frame)
        return True

    def read(self, frame, timeout_ms: int) -> bool:
        return False


# --------------------------------------------------------------------------
# A third-party interface written against the python-can 4.4 plugin API
# --------------------------------------------------------------------------
class LegacyPluginBus(can.BusABC):
    """An interface plugin as written for python-can 4.4.

    It keeps its own cyclic tasks and overrides ``_send_periodic_internal``
    with the 4.4 signature: ``(msgs, period, duration=None, modifier_callback=None)``.
    """

    def __init__(self, channel=None, **kwargs) -> None:
        self.sent: List[can.Message] = []
        self._plugin_lock = threading.Lock()
        self.channel_info = "legacy plugin"
        super().__init__(channel=channel, **kwargs)

    def send(self, msg: can.Message, timeout: Optional[float] = None) -> None:
        self.sent.append(msg)

    def _recv_internal(self, timeout: Optional[float]):
        return None, False

    def _send_periodic_internal(
        self,
        msgs: Union[Sequence[can.Message], can.Message],
        period: float,
        duration: Optional[float] = None,
        modifier_callback=None,
    ):
        return ThreadBasedCyclicSendTask(
            bus=self,
            lock=self._plugin_lock,
            messages=msgs,
            period=period,
            duration=duration,
            modifier_callback=modifier_callback,
        )
