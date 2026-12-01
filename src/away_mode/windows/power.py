"""Windows power & sleep inhibition controller using SetThreadExecutionState."""

from __future__ import annotations

import ctypes
import logging
import sys

from away_mode.config import PowerConfig

logger = logging.getLogger(__name__)

ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_CONTINUOUS = 0x80000000


class WindowsPowerManager:
    """Inhibits Windows sleep and display idle timeout during REMOTE mode."""

    def __init__(self, cfg: PowerConfig) -> None:
        self._cfg = cfg
        self._inhibited = False

    def enter_remote(self) -> None:
        if not self._cfg.inhibit_sleep or sys.platform != "win32":
            return
        # Keep system awake (ES_SYSTEM_REQUIRED) without forcing physical display awake
        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        res = ctypes.windll.kernel32.SetThreadExecutionState(flags)
        if res == 0:
            logger.warning("SetThreadExecutionState(REMOTE) returned 0")
        else:
            self._inhibited = True
            logger.info("Windows sleep inhibition enabled (SetThreadExecutionState)")

    def enter_normal(self) -> None:
        if sys.platform != "win32" or not self._inhibited:
            return
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        self._inhibited = False
        logger.info("Windows sleep inhibition released")

    def cleanup(self) -> None:
        self.enter_normal()
