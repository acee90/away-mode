import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from away_mode.config import PowerConfig
from away_mode.display import MockDisplayBackend
from away_mode.power import (
    AdaptiveProfileController,
    PowerHistoryStore,
    PowerManager,
    PowerStatsTracker,
    compute_cpu_percent,
    compute_rapl_watts,
    read_cpu_rapl_uj,
    read_hwmon_telemetry,
    read_mem_used_percent,
)
from away_mode.state import Mode, StateManager


class TestAdaptivePowerAndTelemetry(unittest.TestCase):
    def test_adaptive_controller_boost_and_cooldown(self) -> None:
        ctrl = AdaptiveProfileController(
            idle_profile="power-saver",
            boost_profile="balanced",
            high_percent=40.0,
            low_percent=15.0,
            boost_hold_sec=10.0,
            cooldown_sec=60.0,
        )
        # Brief spike should not boost
        self.assertIsNone(ctrl.update(55.0, now=0.0))
        self.assertIsNone(ctrl.update(55.0, now=5.0))
        self.assertIsNone(ctrl.update(10.0, now=8.0))
        self.assertEqual(ctrl.current_profile, "power-saver")

        # Sustained high load >= 10s should boost
        self.assertIsNone(ctrl.update(60.0, now=10.0))
        self.assertIsNone(ctrl.update(65.0, now=15.0))
        self.assertEqual(ctrl.update(70.0, now=20.0), "balanced")
        self.assertEqual(ctrl.current_profile, "balanced")

        # Brief low dip should not cool down
        self.assertIsNone(ctrl.update(5.0, now=30.0))
        self.assertIsNone(ctrl.update(30.0, now=50.0))
        self.assertEqual(ctrl.current_profile, "balanced")

        # Sustained low load >= 60s should cool down to power-saver
        self.assertIsNone(ctrl.update(10.0, now=100.0))
        self.assertIsNone(ctrl.update(8.0, now=140.0))
        self.assertEqual(ctrl.update(5.0, now=160.0), "power-saver")
        self.assertEqual(ctrl.current_profile, "power-saver")

    def test_compute_cpu_percent(self) -> None:
        self.assertEqual(compute_cpu_percent((100, 200), (150, 300)), 50.0)
        self.assertEqual(compute_cpu_percent((100, 200), (100, 200)), 0.0)

    def test_read_hwmon_and_meminfo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            h_cpu = root / "hwmon0"
            h_cpu.mkdir()
            (h_cpu / "name").write_text("k10temp\n", encoding="utf-8")
            (h_cpu / "temp1_input").write_text("45200\n", encoding="utf-8")

            h_gpu = root / "hwmon1"
            h_gpu.mkdir()
            (h_gpu / "name").write_text("amdgpu\n", encoding="utf-8")
            (h_gpu / "temp1_input").write_text("41500\n", encoding="utf-8")
            (h_gpu / "power1_average").write_text("12500000\n", encoding="utf-8")

            hw = read_hwmon_telemetry(root)
            self.assertEqual(hw["cpu_temp_c"], 45.2)
            self.assertEqual(hw["gpu_temp_c"], 41.5)
            self.assertEqual(hw["gpu_power_w"], 12.5)

            mem = root / "meminfo"
            mem.write_text("MemTotal:       16000000 kB\nMemAvailable:   12000000 kB\n", encoding="utf-8")
            self.assertEqual(read_mem_used_percent(mem), 25.0)

    @patch.object(PowerManager, "_power_profile_set", return_value=True)
    @patch.object(PowerManager, "_power_profile_get", return_value="balanced")
    def test_power_manager_profile_save_and_restore(self, mock_get, mock_set) -> None:
        cfg = PowerConfig(
            inhibit_sleep=False,
            manage_gnome_power=False,
            remote_power_profile="power-saver",
        )
        pm = PowerManager(cfg, history_db_path=None)
        pm.enter_remote()
        mock_set.assert_called_with("power-saver")

        pm.enter_normal()
        mock_set.assert_called_with("balanced")

    @patch.object(PowerManager, "_power_profile_get", return_value="power-saver")
    def test_state_status_includes_power_telemetry(self, _mock_get) -> None:
        pm = PowerManager(
            PowerConfig(inhibit_sleep=False, manage_gnome_power=False, remote_power_profile="adaptive"),
            history_db_path=None,
        )
        sm = StateManager(MockDisplayBackend(), pm, initial_mode=Mode.NORMAL)
        st = sm.status()
        self.assertIn("power", st)
        self.assertEqual(st["power"]["profile"], "power-saver")
        self.assertEqual(st["power"]["profile_mode"], "adaptive")

    def test_rapl_watts_and_wraparound(self) -> None:
        self.assertEqual(compute_rapl_watts(1_000_000, 11_000_000, 1.0), 10.0)
        # Counter wrap-around
        self.assertEqual(compute_rapl_watts(95_000_000, 5_000_000, 2.0, max_range_uj=100_000_000), 5.0)
        self.assertIsNone(compute_rapl_watts(100, 200, 0.0))

        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td) / "intel-rapl:0"
            pkg.mkdir()
            (pkg / "energy_uj").write_text("42000000\n", encoding="utf-8")
            (pkg / "max_energy_range_uj").write_text("100000000\n", encoding="utf-8")
            self.assertEqual(read_cpu_rapl_uj(Path(td)), (42_000_000, 100_000_000))

    def test_power_stats_tracker_normal_vs_remote_savings(self) -> None:
        tracker = PowerStatsTracker(monitor_watts=30.0, won_per_kwh=200.0)
        tracker.record("NORMAL", 42.0, 10.0)
        tracker.record("REMOTE", 20.0, 3600.0)  # 1 hour saving (22W PC + 30W monitor = 52Wh)
        snap = tracker.snapshot()
        self.assertEqual(snap["normal_avg_w"], 42.0)
        self.assertEqual(snap["remote_avg_w"], 20.0)
        self.assertEqual(snap["delta_w"], 52.0)
        self.assertEqual(snap["delta_percent"], 72)
        self.assertEqual(snap["saved_wh"], 52.0)

    @patch.object(PowerManager, "_power_profile_set", return_value=True)
    @patch.object(PowerManager, "_power_profile_get", return_value="balanced")
    def test_set_power_profile_mode_live_switch_and_validation(self, _mock_get, mock_set) -> None:
        pm = PowerManager(
            PowerConfig(inhibit_sleep=False, manage_gnome_power=False, remote_power_profile="adaptive"),
            history_db_path=None,
        )
        self.assertEqual(pm.set_power_profile_mode("performance", is_remote=True), "performance")
        mock_set.assert_called_with("performance")
        with self.assertRaises(ValueError):
            pm.set_power_profile_mode("turbo-invalid", is_remote=True)

    def test_sqlite_history_persistence_aggregation_and_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "power_history.db"
            now = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)

            store1 = PowerHistoryStore(db_path=db_path, monitor_watts=30.0, won_per_kwh=200.0, flush_interval_sec=3600.0)
            # Record old data that should be pruned (> 90d daily, > 7d hourly)
            store1.record("REMOTE", 20.0, 3600.0, now_dt=now - timedelta(days=95))
            store1.record("REMOTE", 20.0, 3600.0, now_dt=now - timedelta(days=10))
            # Record within 7d and today
            store1.record("NORMAL", 42.0, 60.0, now_dt=now - timedelta(days=3))
            store1.record("REMOTE", 22.0, 3600.0, now_dt=now - timedelta(days=3))
            store1.record("NORMAL", 40.0, 60.0, now_dt=now)
            store1.record("REMOTE", 20.0, 1800.0, now_dt=now)

            # Unflushed pending data is already visible in snapshot
            snap_pending = store1.snapshot(now_dt=now)
            self.assertGreater(snap_pending["saved_wh"], 0.0)
            store1.close()

            # Reopen after simulated reboot
            store2 = PowerHistoryStore(db_path=db_path, monitor_watts=30.0, won_per_kwh=200.0)
            snap = store2.snapshot(now_dt=now)
            hist = snap["history"]
            self.assertEqual(snap["normal_avg_w"], 40.0)
            self.assertEqual(snap["remote_avg_w"], 20.0)
            self.assertEqual(snap["delta_w"], 50.0)
            self.assertEqual(snap["delta_percent"], 71)
            self.assertEqual(hist["today"]["saved_wh"], 25.0)
            self.assertEqual(len(hist["week"]["days"]), 7)
            self.assertEqual(len(hist["month"]["days"]), 30)
            self.assertGreater(hist["week"]["saved_wh"], hist["today"]["saved_wh"])
            self.assertGreater(hist["month"]["saved_wh"], hist["week"]["saved_wh"])
            store2.close()

            # Verify old rows were pruned from SQLite
            conn = sqlite3.connect(str(db_path))
            try:
                days = [r[0] for r in conn.execute("SELECT day FROM daily_power_stats").fetchall()]
                hours = [r[0] for r in conn.execute("SELECT hour FROM hourly_power_stats").fetchall()]
                self.assertNotIn((now - timedelta(days=95)).strftime("%Y-%m-%d"), days)
                self.assertIn((now - timedelta(days=10)).strftime("%Y-%m-%d"), days)
                self.assertNotIn((now - timedelta(days=10)).strftime("%Y-%m-%dT%H"), hours)
                self.assertIn(now.strftime("%Y-%m-%dT%H"), hours)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
