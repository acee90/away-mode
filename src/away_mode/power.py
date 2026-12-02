"""Power, sleep inhibition, adaptive power-profile, and telemetry controller."""

from __future__ import annotations

import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from away_mode.config import PowerConfig

logger = logging.getLogger(__name__)

_CPU_TEMP_DRIVERS = ("k10temp", "coretemp", "zenpower", "cpu_thermal")
_GPU_DRIVERS = ("amdgpu", "radeon", "nouveau")
VALID_POWER_PROFILES = ("adaptive", "power-saver", "balanced", "performance", "none")

if sys.platform == "win32":
    DEFAULT_POWER_DB_PATH = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "away-mode" / "power_history.db"
else:
    DEFAULT_POWER_DB_PATH = Path.home() / ".config" / "away-mode" / "power_history.db"


def _find_rapl_pkg_dir(rapl_root: Path = Path("/sys/class/powercap")) -> Path | None:
    for candidate in (rapl_root / "intel-rapl:0", rapl_root / "intel-rapl" / "intel-rapl:0"):
        if (candidate / "energy_uj").exists():
            return candidate
    return None


def read_cpu_rapl_uj(rapl_root: Path = Path("/sys/class/powercap")) -> tuple[int, int] | None:
    """Read (energy_uj, max_energy_range_uj) from Linux powercap RAPL, or None if unreadable."""
    pkg = _find_rapl_pkg_dir(rapl_root)
    if pkg is None:
        return None
    try:
        energy_uj = int((pkg / "energy_uj").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    max_range = 0
    try:
        max_range = int((pkg / "max_energy_range_uj").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pass
    return energy_uj, max_range


def is_rapl_readable(rapl_root: Path = Path("/sys/class/powercap")) -> bool:
    """Return True if CPU RAPL energy counter is readable by the current user."""
    return read_cpu_rapl_uj(rapl_root) is not None


def compute_rapl_watts(prev_uj: int, curr_uj: int, dt_sec: float, max_range_uj: int = 0) -> float | None:
    """Convert two RAPL energy_uj readings separated by dt_sec into Watts."""
    if dt_sec <= 0:
        return None
    delta = curr_uj - prev_uj
    if delta < 0:
        if max_range_uj > 0:
            delta += max_range_uj
        else:
            return None
    watts = delta / (dt_sec * 1_000_000.0)
    return round(max(0.0, watts), 1)


class PowerStatsTracker:
    """Tracks measured PC wattage in NORMAL vs REMOTE mode and estimates savings."""

    def __init__(self, monitor_watts: float = 30.0, won_per_kwh: float = 200.0) -> None:
        self._monitor_watts = monitor_watts
        self._won_per_kwh = won_per_kwh
        self._lock = threading.Lock()
        self._normal_energy_ws = 0.0
        self._normal_sec = 0.0
        self._normal_samples = 0
        self._remote_energy_ws = 0.0
        self._remote_sec = 0.0
        self._remote_samples = 0
        self._saved_wh = 0.0

    def record(self, mode: str, pc_watts: float, dt_sec: float) -> None:
        if dt_sec <= 0 or pc_watts < 0:
            return
        with self._lock:
            if mode == "REMOTE":
                self._remote_energy_ws += pc_watts * dt_sec
                self._remote_sec += dt_sec
                self._remote_samples += 1
                normal_avg = (self._normal_energy_ws / self._normal_sec) if self._normal_sec > 0 else pc_watts
                pc_delta = max(0.0, normal_avg - pc_watts)
                self._saved_wh += ((pc_delta + self._monitor_watts) * dt_sec) / 3600.0
            else:
                self._normal_energy_ws += pc_watts * dt_sec
                self._normal_sec += dt_sec
                self._normal_samples += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            normal_avg = round(self._normal_energy_ws / self._normal_sec, 1) if self._normal_sec > 0 else None
            remote_avg = round(self._remote_energy_ws / self._remote_sec, 1) if self._remote_sec > 0 else None
            out: dict[str, Any] = {
                "monitor_est_w": round(self._monitor_watts, 1),
                "saved_wh": round(self._saved_wh, 1),
                "saved_won": round((self._saved_wh / 1000.0) * self._won_per_kwh, 1),
                "normal_samples": self._normal_samples,
                "remote_samples": self._remote_samples,
            }
            if normal_avg is not None:
                out["normal_avg_w"] = normal_avg
            if remote_avg is not None:
                out["remote_avg_w"] = remote_avg
            if normal_avg is not None and remote_avg is not None:
                normal_total = normal_avg + self._monitor_watts
                delta_w = round(max(0.0, normal_total - remote_avg), 1)
                out["delta_w"] = delta_w
                out["delta_percent"] = int(round((delta_w / normal_total) * 100)) if normal_total > 0 else 0
            return out


class PowerHistoryStore:
    """Persistent local SQLite store for 7-day hourly and 90-day daily power rollups."""

    def __init__(
        self,
        db_path: Path | str | None = DEFAULT_POWER_DB_PATH,
        monitor_watts: float = 30.0,
        won_per_kwh: float = 200.0,
        flush_interval_sec: float = 60.0,
    ) -> None:
        self._monitor_watts = monitor_watts
        self._won_per_kwh = won_per_kwh
        self._flush_interval_sec = max(0.0, flush_interval_sec)
        self._lock = threading.Lock()
        self._closed = False
        self._last_flush = time.monotonic()
        self._last_prune = 0.0
        self._normal_samples = 0
        self._remote_samples = 0
        self._pending_daily: dict[str, list[float]] = {}
        self._pending_hourly: dict[str, list[float]] = {}

        if db_path is None or str(db_path) == ":memory:":
            target = ":memory:"
        else:
            p = Path(db_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            target = str(p)

        self._conn = sqlite3.connect(target, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS daily_power_stats (
                day TEXT PRIMARY KEY,
                normal_ws REAL NOT NULL DEFAULT 0,
                normal_sec REAL NOT NULL DEFAULT 0,
                remote_ws REAL NOT NULL DEFAULT 0,
                remote_sec REAL NOT NULL DEFAULT 0,
                saved_wh REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS hourly_power_stats (
                hour TEXT PRIMARY KEY,
                normal_ws REAL NOT NULL DEFAULT 0,
                normal_sec REAL NOT NULL DEFAULT 0,
                remote_ws REAL NOT NULL DEFAULT 0,
                remote_sec REAL NOT NULL DEFAULT 0,
                saved_wh REAL NOT NULL DEFAULT 0
            );
            """
        )
        self._conn.commit()

    def _get_normal_baseline_locked(self, today_key: str) -> float | None:
        # Check today's pending + DB normal average first, then recent 7-day DB average
        n_ws, n_sec = 0.0, 0.0
        if today_key in self._pending_daily:
            n_ws += self._pending_daily[today_key][0]
            n_sec += self._pending_daily[today_key][1]
        row = self._conn.execute(
            "SELECT normal_ws, normal_sec FROM daily_power_stats WHERE day = ?",
            (today_key,),
        ).fetchone()
        if row:
            n_ws += float(row[0])
            n_sec += float(row[1])
        if n_sec > 0:
            return n_ws / n_sec
        agg = self._conn.execute(
            "SELECT SUM(normal_ws), SUM(normal_sec) FROM daily_power_stats WHERE normal_sec > 0"
        ).fetchone()
        if agg and agg[1] and float(agg[1]) > 0:
            return float(agg[0]) / float(agg[1])
        return None

    def record(
        self,
        mode: str,
        pc_watts: float,
        dt_sec: float,
        now_dt: datetime | None = None,
    ) -> None:
        if dt_sec <= 0 or pc_watts < 0:
            return
        dt = now_dt or datetime.now().astimezone()
        day_key = dt.strftime("%Y-%m-%d")
        hour_key = dt.strftime("%Y-%m-%dT%H")
        should_flush = False

        with self._lock:
            if self._closed:
                return
            d_bucket = self._pending_daily.setdefault(day_key, [0.0, 0.0, 0.0, 0.0, 0.0])
            h_bucket = self._pending_hourly.setdefault(hour_key, [0.0, 0.0, 0.0, 0.0, 0.0])
            if mode == "REMOTE":
                baseline = self._get_normal_baseline_locked(day_key)
                pc_delta = max(0.0, (baseline - pc_watts)) if baseline is not None else 0.0
                saved_wh = ((pc_delta + self._monitor_watts) * dt_sec) / 3600.0
                energy_ws = pc_watts * dt_sec
                d_bucket[2] += energy_ws
                d_bucket[3] += dt_sec
                d_bucket[4] += saved_wh
                h_bucket[2] += energy_ws
                h_bucket[3] += dt_sec
                h_bucket[4] += saved_wh
                self._remote_samples += 1
            else:
                energy_ws = pc_watts * dt_sec
                d_bucket[0] += energy_ws
                d_bucket[1] += dt_sec
                h_bucket[0] += energy_ws
                h_bucket[1] += dt_sec
                self._normal_samples += 1

            if (time.monotonic() - self._last_flush) >= self._flush_interval_sec:
                should_flush = True

        if should_flush:
            self.flush(now_dt=dt)

    def flush(self, now_dt: datetime | None = None) -> None:
        dt = now_dt or datetime.now().astimezone()
        with self._lock:
            if self._closed:
                return
            daily_items = list(self._pending_daily.items())
            hourly_items = list(self._pending_hourly.items())
            do_prune = now_dt is not None or (time.monotonic() - self._last_prune) >= 3600.0
            if not daily_items and not hourly_items and not do_prune:
                return

            with self._conn:
                for key, vals in daily_items:
                    self._conn.execute(
                        """
                        INSERT INTO daily_power_stats (day, normal_ws, normal_sec, remote_ws, remote_sec, saved_wh)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(day) DO UPDATE SET
                            normal_ws = normal_ws + excluded.normal_ws,
                            normal_sec = normal_sec + excluded.normal_sec,
                            remote_ws = remote_ws + excluded.remote_ws,
                            remote_sec = remote_sec + excluded.remote_sec,
                            saved_wh = saved_wh + excluded.saved_wh
                        """,
                        (key, vals[0], vals[1], vals[2], vals[3], vals[4]),
                    )
                for key, vals in hourly_items:
                    self._conn.execute(
                        """
                        INSERT INTO hourly_power_stats (hour, normal_ws, normal_sec, remote_ws, remote_sec, saved_wh)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(hour) DO UPDATE SET
                            normal_ws = normal_ws + excluded.normal_ws,
                            normal_sec = normal_sec + excluded.normal_sec,
                            remote_ws = remote_ws + excluded.remote_ws,
                            remote_sec = remote_sec + excluded.remote_sec,
                            saved_wh = saved_wh + excluded.saved_wh
                        """,
                        (key, vals[0], vals[1], vals[2], vals[3], vals[4]),
                    )
                if do_prune:
                    daily_cutoff = (dt.date() - timedelta(days=90)).isoformat()
                    hourly_cutoff = (dt - timedelta(days=7)).strftime("%Y-%m-%dT%H")
                    self._conn.execute("DELETE FROM daily_power_stats WHERE day < ?", (daily_cutoff,))
                    self._conn.execute("DELETE FROM hourly_power_stats WHERE hour < ?", (hourly_cutoff,))
                    self._last_prune = time.monotonic()

            self._pending_daily.clear()
            self._pending_hourly.clear()
            self._last_flush = time.monotonic()

    def _summarize_rows(self, rows: list[tuple[float, float, float, float, float]]) -> dict[str, Any]:
        n_ws = sum(r[0] for r in rows)
        n_sec = sum(r[1] for r in rows)
        r_ws = sum(r[2] for r in rows)
        r_sec = sum(r[3] for r in rows)
        saved_wh = sum(r[4] for r in rows)
        normal_avg = round(n_ws / n_sec, 1) if n_sec > 0 else None
        remote_avg = round(r_ws / r_sec, 1) if r_sec > 0 else None
        summary: dict[str, Any] = {
            "saved_wh": round(saved_wh, 1),
            "saved_won": round((saved_wh / 1000.0) * self._won_per_kwh, 1),
            "normal_sec": round(n_sec, 1),
            "remote_sec": round(r_sec, 1),
        }
        if normal_avg is not None:
            summary["normal_avg_w"] = normal_avg
        if remote_avg is not None:
            summary["remote_avg_w"] = remote_avg
        if normal_avg is not None and remote_avg is not None:
            normal_total = normal_avg + self._monitor_watts
            delta_w = round(max(0.0, normal_total - remote_avg), 1)
            summary["delta_w"] = delta_w
            summary["delta_percent"] = int(round((delta_w / normal_total) * 100)) if normal_total > 0 else 0
        return summary

    def snapshot(self, now_dt: datetime | None = None) -> dict[str, Any]:
        dt = now_dt or datetime.now().astimezone()
        today_date = dt.date()
        cutoff_90 = (today_date - timedelta(days=89)).isoformat()

        with self._lock:
            if self._closed:
                return {"monitor_est_w": round(self._monitor_watts, 1), "saved_wh": 0.0, "saved_won": 0.0}

            merged: dict[str, list[float]] = {}
            for row in self._conn.execute(
                """
                SELECT day, normal_ws, normal_sec, remote_ws, remote_sec, saved_wh
                FROM daily_power_stats
                WHERE day >= ?
                """,
                (cutoff_90,),
            ).fetchall():
                merged[str(row[0])] = [float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])]

            for day_key, vals in self._pending_daily.items():
                if day_key < cutoff_90:
                    continue
                cur = merged.setdefault(day_key, [0.0, 0.0, 0.0, 0.0, 0.0])
                for i in range(5):
                    cur[i] += vals[i]

            normal_samples = self._normal_samples
            remote_samples = self._remote_samples

        def _range_rows(num_days: int) -> list[tuple[str, tuple[float, float, float, float, float]]]:
            out: list[tuple[str, tuple[float, float, float, float, float]]] = []
            for offset in range(num_days - 1, -1, -1):
                key = (today_date - timedelta(days=offset)).isoformat()
                vals = merged.get(key, [0.0, 0.0, 0.0, 0.0, 0.0])
                out.append((key, (vals[0], vals[1], vals[2], vals[3], vals[4])))
            return out

        today_rows = _range_rows(1)
        week_rows = _range_rows(7)
        month_rows = _range_rows(30)
        quarter_rows = _range_rows(90)

        today_sum = self._summarize_rows([r[1] for r in today_rows])
        week_sum = self._summarize_rows([r[1] for r in week_rows])
        week_sum["days"] = [
            {"day": k, "saved_wh": round(v[4], 1), "remote_sec": round(v[3], 1)} for k, v in week_rows
        ]
        month_sum = self._summarize_rows([r[1] for r in month_rows])
        month_sum["days"] = [
            {"day": k, "saved_wh": round(v[4], 1), "remote_sec": round(v[3], 1)} for k, v in month_rows
        ]
        quarter_sum = self._summarize_rows([r[1] for r in quarter_rows])

        baseline = today_sum if ("normal_avg_w" in today_sum and "remote_avg_w" in today_sum) else week_sum
        if "normal_avg_w" not in baseline and "normal_avg_w" not in today_sum:
            baseline = quarter_sum

        out: dict[str, Any] = {
            "monitor_est_w": round(self._monitor_watts, 1),
            "saved_wh": today_sum["saved_wh"],
            "saved_won": today_sum["saved_won"],
            "normal_samples": normal_samples,
            "remote_samples": remote_samples,
            "history": {
                "today": today_sum,
                "week": week_sum,
                "month": month_sum,
                "quarter": quarter_sum,
            },
        }
        for key in ("normal_avg_w", "remote_avg_w", "delta_w", "delta_percent"):
            if key in today_sum:
                out[key] = today_sum[key]
            elif key in baseline:
                out[key] = baseline[key]
        return out

    def close(self) -> None:
        try:
            self.flush()
        except Exception:
            pass
        with self._lock:
            if not self._closed:
                self._closed = True
                try:
                    self._conn.close()
                except Exception:
                    pass


def read_cpu_times(proc_stat: Path = Path("/proc/stat")) -> tuple[int, int] | None:
    """Read aggregate (idle, total) CPU jiffies from /proc/stat."""
    try:
        first_line = proc_stat.read_text(encoding="utf-8").splitlines()[0]
    except OSError:
        return None
    parts = first_line.split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    try:
        vals = [int(x) for x in parts[1:]]
    except ValueError:
        return None
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    total = sum(vals)
    return idle, total


def compute_cpu_percent(prev: tuple[int, int], curr: tuple[int, int]) -> float:
    """Compute CPU utilization percentage (0.0..100.0) between two /proc/stat snapshots."""
    delta_total = curr[1] - prev[1]
    if delta_total <= 0:
        return 0.0
    delta_idle = max(0, curr[0] - prev[0])
    busy = max(0, delta_total - delta_idle)
    return round(min(100.0, (busy / delta_total) * 100.0), 1)


def read_mem_used_percent(meminfo: Path = Path("/proc/meminfo")) -> float | None:
    """Compute RAM utilization percentage from /proc/meminfo."""
    try:
        lines = meminfo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    total_kb = avail_kb = 0
    for line in lines:
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                total_kb = int(parts[1])
        elif line.startswith("MemAvailable:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                avail_kb = int(parts[1])
    if total_kb <= 0:
        return None
    used = max(0, total_kb - avail_kb)
    return round((used / total_kb) * 100.0, 1)


def _read_int_file(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def read_hwmon_telemetry(hwmon_root: Path = Path("/sys/class/hwmon")) -> dict[str, float]:
    """Read CPU temp, GPU temp, and GPU power (W) from Linux hwmon sysfs."""
    result: dict[str, float] = {}
    if not hwmon_root.is_dir():
        return result

    fallback_cpu_temp: float | None = None
    for entry in sorted(hwmon_root.iterdir()):
        name_file = entry / "name"
        try:
            driver = name_file.read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue

        if driver in _CPU_TEMP_DRIVERS and "cpu_temp_c" not in result:
            raw = _read_int_file(entry / "temp1_input")
            if raw is not None:
                result["cpu_temp_c"] = round(raw / 1000.0, 1)
        elif driver == "acpitz" and fallback_cpu_temp is None:
            raw = _read_int_file(entry / "temp1_input")
            if raw is not None:
                fallback_cpu_temp = round(raw / 1000.0, 1)
        elif driver in _GPU_DRIVERS:
            if "gpu_temp_c" not in result:
                raw_t = _read_int_file(entry / "temp1_input")
                if raw_t is not None:
                    result["gpu_temp_c"] = round(raw_t / 1000.0, 1)
            if "gpu_power_w" not in result:
                raw_p = _read_int_file(entry / "power1_average")
                if raw_p is None:
                    raw_p = _read_int_file(entry / "power1_input")
                if raw_p is not None:
                    result["gpu_power_w"] = round(raw_p / 1_000_000.0, 1)

    if "cpu_temp_c" not in result and fallback_cpu_temp is not None:
        result["cpu_temp_c"] = fallback_cpu_temp

    return result


class AdaptiveProfileController:
    """Switches between idle (power-saver) and boost (balanced/performance) based on sustained CPU load."""

    def __init__(
        self,
        idle_profile: str = "power-saver",
        boost_profile: str = "balanced",
        high_percent: float = 40.0,
        low_percent: float = 15.0,
        boost_hold_sec: float = 10.0,
        cooldown_sec: float = 60.0,
    ) -> None:
        self._idle_profile = idle_profile
        self._boost_profile = boost_profile
        self._high_percent = high_percent
        self._low_percent = low_percent
        self._boost_hold_sec = max(0.0, boost_hold_sec)
        self._cooldown_sec = max(0.0, cooldown_sec)
        self.current_profile = idle_profile
        self._high_since: float | None = None
        self._low_since: float | None = None

    def update(self, cpu_percent: float, now: float) -> str | None:
        """Feed a CPU sample; returns the new profile name if a switch should happen."""
        if self._idle_profile == self._boost_profile:
            return None

        if self.current_profile == self._idle_profile:
            if cpu_percent >= self._high_percent:
                if self._high_since is None:
                    self._high_since = now
                if (now - self._high_since) >= self._boost_hold_sec:
                    self.current_profile = self._boost_profile
                    self._high_since = None
                    self._low_since = None
                    return self.current_profile
            else:
                self._high_since = None
        else:
            if cpu_percent <= self._low_percent:
                if self._low_since is None:
                    self._low_since = now
                if (now - self._low_since) >= self._cooldown_sec:
                    self.current_profile = self._idle_profile
                    self._low_since = None
                    self._high_since = None
                    return self.current_profile
            else:
                self._low_since = None
        return None


@dataclass
class _SavedGnomePower:
    idle_delay: str | None = None
    sleep_ac_type: str | None = None
    sleep_battery_type: str | None = None
    lock_enabled: str | None = None
    idle_activation_enabled: str | None = None


class PowerManager:
    """Inhibits OS suspend/idle sleep, manages adaptive power profile in REMOTE mode, and provides telemetry."""

    def __init__(self, cfg: PowerConfig, history_db_path: Path | str | None = DEFAULT_POWER_DB_PATH) -> None:
        self._cfg = cfg
        self._inhibit_proc: subprocess.Popen | None = None
        self._saved_gnome: _SavedGnomePower | None = None
        self._saved_power_profile: str | None = None
        self._adaptive_stop = threading.Event()
        self._adaptive_thread: threading.Thread | None = None
        self._monitor_stop = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._on_telemetry_update: Callable[[], None] | None = None
        self._last_cpu_percent: float | None = None
        self._last_cpu_times: tuple[int, int] | None = read_cpu_times()
        self._last_cpu_power_w: float | None = None
        self._last_rapl: tuple[int, int, float] | None = None
        rapl_init = read_cpu_rapl_uj()
        if rapl_init is not None:
            self._last_rapl = (rapl_init[0], rapl_init[1], time.monotonic())
        self._stats = PowerHistoryStore(db_path=history_db_path)

    @staticmethod
    def _gsettings_get(schema: str, key: str) -> str | None:
        proc = subprocess.run(["gsettings", "get", schema, key], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return proc.stdout.strip()
        return None

    @staticmethod
    def _gsettings_set(schema: str, key: str, value: str) -> None:
        proc = subprocess.run(["gsettings", "set", schema, key, value], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            logger.warning("gsettings set %s %s %s failed: %s", schema, key, value, proc.stderr.strip())

    @staticmethod
    def _power_profile_get() -> str | None:
        try:
            proc = subprocess.run(["powerprofilesctl", "get"], capture_output=True, text=True, check=False)
            if proc.returncode == 0:
                val = proc.stdout.strip()
                return val or None
        except FileNotFoundError:
            return None
        return None

    @staticmethod
    def _power_profile_set(profile: str) -> bool:
        try:
            proc = subprocess.run(["powerprofilesctl", "set", profile], capture_output=True, text=True, check=False)
            if proc.returncode == 0:
                return True
            logger.warning("powerprofilesctl set %s failed: %s", profile, proc.stderr.strip())
        except FileNotFoundError:
            logger.debug("powerprofilesctl not found; skipping power profile switch")
        return False

    def _start_adaptive_profile(self) -> None:
        self._stop_adaptive_profile()
        self._adaptive_stop.clear()
        poll_sec = max(1.0, float(self._cfg.adaptive_poll_sec))
        controller = AdaptiveProfileController(
            idle_profile="power-saver",
            boost_profile=self._cfg.adaptive_boost_profile or "balanced",
            high_percent=float(self._cfg.adaptive_cpu_high_percent),
            low_percent=float(self._cfg.adaptive_cpu_low_percent),
            boost_hold_sec=float(self._cfg.adaptive_boost_hold_sec),
            cooldown_sec=float(self._cfg.adaptive_cooldown_sec),
        )

        def _loop() -> None:
            prev = read_cpu_times()
            while not self._adaptive_stop.wait(poll_sec):
                curr = read_cpu_times()
                if prev is not None and curr is not None:
                    cpu_pct = compute_cpu_percent(prev, curr)
                    self._last_cpu_percent = cpu_pct
                    next_profile = controller.update(cpu_pct, time.monotonic())
                    if next_profile is not None:
                        if self._power_profile_set(next_profile):
                            logger.info(
                                "Adaptive power profile switched to '%s' (cpu=%.1f%%)",
                                next_profile,
                                cpu_pct,
                            )
                            if self._on_telemetry_update is not None:
                                try:
                                    self._on_telemetry_update()
                                except Exception:
                                    pass
                prev = curr

        self._adaptive_thread = threading.Thread(target=_loop, name="away-mode-power-adaptive", daemon=True)
        self._adaptive_thread.start()

    def _stop_adaptive_profile(self) -> None:
        self._adaptive_stop.set()
        if self._adaptive_thread is not None and self._adaptive_thread.is_alive():
            self._adaptive_thread.join(timeout=2.0)
        self._adaptive_thread = None

    def _sample_power_step(self, mode: str, dt_override: float | None = None) -> None:
        now = time.monotonic()
        curr_times = read_cpu_times()
        if self._last_cpu_times is not None and curr_times is not None:
            self._last_cpu_percent = compute_cpu_percent(self._last_cpu_times, curr_times)
        if curr_times is not None:
            self._last_cpu_times = curr_times

        rapl_now = read_cpu_rapl_uj()
        if rapl_now is not None:
            if self._last_rapl is not None:
                prev_uj, prev_max, prev_t = self._last_rapl
                dt = dt_override if dt_override is not None else (now - prev_t)
                cpu_w = compute_rapl_watts(prev_uj, rapl_now[0], dt, max_range_uj=rapl_now[1] or prev_max)
                if cpu_w is not None:
                    self._last_cpu_power_w = cpu_w
            self._last_rapl = (rapl_now[0], rapl_now[1], now)

        hw = read_hwmon_telemetry()
        gpu_w = hw.get("gpu_power_w")
        cpu_w = self._last_cpu_power_w
        if cpu_w is not None or gpu_w is not None:
            total_w = round((cpu_w or 0.0) + (gpu_w or 0.0), 1)
            dt_stat = dt_override if dt_override is not None else 10.0
            self._stats.record(mode, total_w, dt_stat)

    def start_monitoring(
        self,
        get_mode: Callable[[], str],
        on_update: Callable[[], None] | None = None,
        interval_sec: float = 10.0,
    ) -> None:
        self.stop_monitoring()
        self._on_telemetry_update = on_update
        self._monitor_stop.clear()
        poll = max(2.0, interval_sec)

        def _loop() -> None:
            last_t = time.monotonic()
            while not self._monitor_stop.wait(poll):
                now = time.monotonic()
                dt = max(0.5, now - last_t)
                last_t = now
                try:
                    self._sample_power_step(get_mode(), dt_override=dt)
                    if self._on_telemetry_update is not None:
                        self._on_telemetry_update()
                except Exception:
                    logger.debug("Power telemetry sampling error", exc_info=True)

        self._monitor_thread = threading.Thread(target=_loop, name="away-mode-power-monitor", daemon=True)
        self._monitor_thread.start()

    def stop_monitoring(self) -> None:
        self._monitor_stop.set()
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=2.0)
        self._monitor_thread = None
        if hasattr(self._stats, "flush"):
            try:
                self._stats.flush()
            except Exception:
                logger.debug("Failed to flush power history", exc_info=True)

    def set_power_profile_mode(self, profile_mode: str, is_remote: bool) -> str:
        mode = (profile_mode or "").strip().lower()
        if mode not in VALID_POWER_PROFILES:
            raise ValueError(f"Unsupported power profile mode: {profile_mode}")
        self._cfg.remote_power_profile = mode
        if is_remote:
            self._stop_adaptive_profile()
            if mode == "none":
                if self._saved_power_profile is not None:
                    self._power_profile_set(self._saved_power_profile)
            else:
                if self._saved_power_profile is None:
                    self._saved_power_profile = self._power_profile_get()
                if mode == "adaptive":
                    self._power_profile_set("power-saver")
                    self._start_adaptive_profile()
                else:
                    self._power_profile_set(mode)
        return mode

    def enter_remote(self) -> None:
        if self._cfg.inhibit_sleep and self._inhibit_proc is None:
            try:
                # Hold an inhibitor lock for idle, sleep, and lid switch while REMOTE is active
                self._inhibit_proc = subprocess.Popen(
                    [
                        "systemd-inhibit",
                        "--what=idle:sleep:handle-lid-switch",
                        "--who=away-mode",
                        "--why=Remote control mode active (Always On)",
                        "--mode=block",
                        "sleep",
                        "infinity",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                logger.info("Started systemd-inhibit lock (pid=%s)", self._inhibit_proc.pid)
            except FileNotFoundError:
                logger.warning("systemd-inhibit not found; skipping inhibitor lock")

        if self._cfg.manage_gnome_power and self._saved_gnome is None:
            self._saved_gnome = _SavedGnomePower(
                idle_delay=self._gsettings_get("org.gnome.desktop.session", "idle-delay"),
                sleep_ac_type=self._gsettings_get("org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type"),
                sleep_battery_type=self._gsettings_get(
                    "org.gnome.settings-daemon.plugins.power", "sleep-inactive-battery-type"
                ),
                lock_enabled=self._gsettings_get("org.gnome.desktop.screensaver", "lock-enabled"),
                idle_activation_enabled=self._gsettings_get(
                    "org.gnome.desktop.screensaver", "idle-activation-enabled"
                ),
            )
            if self._saved_gnome.idle_delay is not None:
                self._gsettings_set("org.gnome.desktop.session", "idle-delay", "uint32 0")
            if self._saved_gnome.sleep_ac_type is not None:
                self._gsettings_set("org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type", "'nothing'")
            if self._saved_gnome.sleep_battery_type is not None:
                self._gsettings_set(
                    "org.gnome.settings-daemon.plugins.power", "sleep-inactive-battery-type", "'nothing'"
                )
            if self._saved_gnome.lock_enabled is not None:
                self._gsettings_set("org.gnome.desktop.screensaver", "lock-enabled", "false")
            if self._saved_gnome.idle_activation_enabled is not None:
                self._gsettings_set("org.gnome.desktop.screensaver", "idle-activation-enabled", "false")
            logger.info("Applied GNOME Always-On power settings")

        mode = (self._cfg.remote_power_profile or "none").strip().lower()
        if mode != "none":
            if self._saved_power_profile is None:
                self._saved_power_profile = self._power_profile_get()
            if mode == "adaptive":
                if self._power_profile_set("power-saver"):
                    logger.info(
                        "Applied adaptive REMOTE power profile (idle='power-saver', boost='%s')",
                        self._cfg.adaptive_boost_profile,
                    )
                self._start_adaptive_profile()
            else:
                if self._power_profile_set(mode):
                    logger.info("Applied REMOTE power profile: %s", mode)

    def enter_normal(self) -> None:
        self._stop_adaptive_profile()
        if self._saved_power_profile is not None:
            if self._power_profile_set(self._saved_power_profile):
                logger.info("Restored original power profile: %s", self._saved_power_profile)
            self._saved_power_profile = None

        if self._inhibit_proc is not None:
            try:
                self._inhibit_proc.terminate()
                self._inhibit_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._inhibit_proc.kill()
            finally:
                self._inhibit_proc = None
            logger.info("Released systemd-inhibit lock")

        if self._cfg.manage_gnome_power and self._saved_gnome is not None:
            if self._saved_gnome.idle_delay is not None:
                self._gsettings_set("org.gnome.desktop.session", "idle-delay", self._saved_gnome.idle_delay)
            if self._saved_gnome.sleep_ac_type is not None:
                self._gsettings_set(
                    "org.gnome.settings-daemon.plugins.power",
                    "sleep-inactive-ac-type",
                    self._saved_gnome.sleep_ac_type,
                )
            if self._saved_gnome.sleep_battery_type is not None:
                self._gsettings_set(
                    "org.gnome.settings-daemon.plugins.power",
                    "sleep-inactive-battery-type",
                    self._saved_gnome.sleep_battery_type,
                )
            if self._saved_gnome.lock_enabled is not None:
                self._gsettings_set("org.gnome.desktop.screensaver", "lock-enabled", self._saved_gnome.lock_enabled)
            if self._saved_gnome.idle_activation_enabled is not None:
                self._gsettings_set(
                    "org.gnome.desktop.screensaver",
                    "idle-activation-enabled",
                    self._saved_gnome.idle_activation_enabled,
                )
            self._saved_gnome = None
            logger.info("Restored original GNOME power settings")

    def telemetry(self) -> dict[str, Any]:
        """Return current power profile, CPU/RAM load, and thermal/wattage sensors."""
        data: dict[str, Any] = {
            "profile_mode": (self._cfg.remote_power_profile or "none").strip().lower(),
            "cpu_rapl_available": is_rapl_readable(),
        }
        profile = self._power_profile_get()
        if profile is not None:
            data["profile"] = profile

        curr_times = read_cpu_times()
        if self._last_cpu_percent is not None:
            data["cpu_percent"] = self._last_cpu_percent
        elif self._last_cpu_times is not None and curr_times is not None:
            data["cpu_percent"] = compute_cpu_percent(self._last_cpu_times, curr_times)
        if curr_times is not None:
            self._last_cpu_times = curr_times

        mem_pct = read_mem_used_percent()
        if mem_pct is not None:
            data["mem_used_percent"] = mem_pct

        data.update(read_hwmon_telemetry())
        if self._last_cpu_power_w is not None:
            data["cpu_power_w"] = self._last_cpu_power_w
        if "cpu_power_w" in data or "gpu_power_w" in data:
            data["total_power_w"] = round(float(data.get("cpu_power_w", 0.0)) + float(data.get("gpu_power_w", 0.0)), 1)

        stats = self._stats.snapshot()
        if stats:
            data["stats"] = stats
        return data

    def cleanup(self) -> None:
        """Ensure inhibitor lock and power settings are restored on shutdown."""
        self.stop_monitoring()
        self.enter_normal()
        if hasattr(self._stats, "close"):
            self._stats.close()


class MockPowerManager:
    """In-memory power manager for testing."""

    def __init__(self) -> None:
        self.inhibited = False

    def enter_remote(self) -> None:
        self.inhibited = True

    def enter_normal(self) -> None:
        self.inhibited = False

    def cleanup(self) -> None:
        self.inhibited = False
