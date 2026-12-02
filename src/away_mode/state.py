"""State machine for away-mode (NORMAL <-> REMOTE)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class Mode(str, Enum):
    NORMAL = "NORMAL"
    REMOTE = "REMOTE"


class DisplayController(Protocol):
    def enter_remote(self) -> None: ...
    def enter_normal(self) -> None: ...


class PowerController(Protocol):
    def enter_remote(self) -> None: ...
    def enter_normal(self) -> None: ...


@dataclass(frozen=True)
class TransitionResult:
    previous: Mode
    current: Mode
    changed: bool
    reason: str
    timestamp: str


class StateManager:
    """Thread-safe, idempotent state machine for NORMAL <-> REMOTE."""

    def __init__(
        self,
        display: DisplayController,
        power: PowerController,
        initial_mode: Mode = Mode.NORMAL,
    ) -> None:
        self._display = display
        self._power = power
        self._mode = initial_mode
        self._lock = threading.Lock()
        self._last_reason = "boot_init"
        self._last_changed_at = datetime.now(timezone.utc).isoformat()
        self._listeners: list[Callable[[TransitionResult], None]] = []
        self._telemetry_listeners: list[Callable[[], None]] = []

    def subscribe(self, callback: Callable[[TransitionResult], None]) -> None:
        """Register a callback invoked after every actual state transition."""
        with self._lock:
            self._listeners.append(callback)

    def subscribe_telemetry(self, callback: Callable[[], None]) -> None:
        """Register a callback invoked when power telemetry or profile settings change."""
        with self._lock:
            self._telemetry_listeners.append(callback)

    def notify_telemetry(self) -> None:
        with self._lock:
            listeners = list(self._telemetry_listeners)
        for cb in listeners:
            try:
                cb()
            except Exception:
                logger.exception("Telemetry listener failed")

    def set_power_profile(self, profile_mode: str, reason: str = "manual") -> dict[str, Any]:
        """Update remote power profile mode and notify telemetry listeners."""
        with self._lock:
            setter = getattr(self._power, "set_power_profile_mode", None)
            if callable(setter):
                setter(profile_mode, is_remote=(self._mode == Mode.REMOTE))
                logger.info("Power profile mode set to '%s' (reason=%s)", profile_mode, reason)
        self.notify_telemetry()
        return self.status()

    @property
    def mode(self) -> Mode:
        with self._lock:
            return self._mode

    def status(self) -> dict[str, Any]:
        with self._lock:
            payload: dict[str, Any] = {
                "mode": self._mode.value,
                "state": "on" if self._mode == Mode.REMOTE else "off",
                "last_reason": self._last_reason,
                "last_changed_at": self._last_changed_at,
            }
        telemetry_fn = getattr(self._power, "telemetry", None)
        if callable(telemetry_fn):
            try:
                power_info = telemetry_fn()
                if power_info:
                    payload["power"] = power_info
            except Exception:
                logger.debug("Failed to collect power telemetry", exc_info=True)
        return payload

    def set_mode(self, target: Mode, reason: str = "manual") -> TransitionResult:
        """Transition idempotently to target mode."""
        with self._lock:
            prev = self._mode
            if prev == target:
                logger.debug("Idempotent no-op: already in %s (reason=%s)", target.value, reason)
                return TransitionResult(
                    previous=prev,
                    current=self._mode,
                    changed=False,
                    reason=reason,
                    timestamp=self._last_changed_at,
                )

            logger.info("Transitioning %s -> %s (reason=%s)", prev.value, target.value, reason)
            if target == Mode.REMOTE:
                # 1. Inhibit system suspend / idle sleep & settle GNOME power settings first
                self._power.enter_remote()
                # 2. Turn off physical monitor / switch to virtual display
                self._display.enter_remote()
            else:
                # 1. Enable physical monitor as primary, then disable virtual display
                self._display.enter_normal()
                # 2. Restore original power/sleep policy
                self._power.enter_normal()

            self._mode = target
            self._last_reason = reason
            self._last_changed_at = datetime.now(timezone.utc).isoformat()
            result = TransitionResult(
                previous=prev,
                current=self._mode,
                changed=True,
                reason=reason,
                timestamp=self._last_changed_at,
            )
            listeners = list(self._listeners)

        for cb in listeners:
            try:
                cb(result)
            except Exception:
                logger.exception("State listener failed")
        return result

    def toggle(self, reason: str = "toggle") -> TransitionResult:
        with self._lock:
            target = Mode.NORMAL if self._mode == Mode.REMOTE else Mode.REMOTE
        return self.set_mode(target, reason=reason)
