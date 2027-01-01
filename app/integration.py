"""Read-only health contract. No file access, device control or network I/O."""

from collections.abc import Callable
from typing import Protocol

import psutil


class Monitor(Protocol):
    def configure(
        self, firmware: str, interface: str, log: Callable[[str], None]
    ) -> None: ...
    def status(self) -> dict: ...


class MockMonitor:
    def configure(self, firmware, interface, log):
        self.firmware = firmware
        self.interface = interface
        log("Mock configuration loaded")

    def status(self):
        p = psutil.Process()
        return dict(
            mode="Mock",
            process="Manager",
            pid=p.pid,
            started=p.create_time(),
            state=p.status(),
            firmware=self.firmware,
            interface=self.interface,
        )
