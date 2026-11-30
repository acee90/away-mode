import unittest

from away_mode.display import MockDisplayBackend
from away_mode.power import MockPowerManager
from away_mode.state import Mode, StateManager


class TestStateManager(unittest.TestCase):
    def setUp(self) -> None:
        self.display = MockDisplayBackend()
        self.power = MockPowerManager()
        self.sm = StateManager(self.display, self.power, initial_mode=Mode.NORMAL)

    def test_initial_mode_is_normal(self) -> None:
        self.assertEqual(self.sm.mode, Mode.NORMAL)
        self.assertFalse(self.power.inhibited)

    def test_idempotent_transitions(self) -> None:
        # NORMAL -> NORMAL is no-op
        res0 = self.sm.set_mode(Mode.NORMAL, reason="init")
        self.assertFalse(res0.changed)
        self.assertEqual(self.display.events, [])

        # NORMAL -> REMOTE
        res1 = self.sm.set_mode(Mode.REMOTE, reason="manual")
        self.assertTrue(res1.changed)
        self.assertEqual(res1.previous, Mode.NORMAL)
        self.assertEqual(res1.current, Mode.REMOTE)
        self.assertTrue(self.power.inhibited)
        self.assertEqual(self.display.events, ["enter_remote"])

        # REMOTE -> REMOTE is no-op
        res2 = self.sm.set_mode(Mode.REMOTE, reason="manual_repeat")
        self.assertFalse(res2.changed)
        self.assertEqual(self.display.events, ["enter_remote"])

        # REMOTE -> NORMAL
        res3 = self.sm.set_mode(Mode.NORMAL, reason="failsafe")
        self.assertTrue(res3.changed)
        self.assertEqual(res3.current, Mode.NORMAL)
        self.assertFalse(self.power.inhibited)
        self.assertEqual(self.display.events, ["enter_remote", "enter_normal"])

    def test_toggle(self) -> None:
        res1 = self.sm.toggle()
        self.assertEqual(res1.current, Mode.REMOTE)
        res2 = self.sm.toggle()
        self.assertEqual(res2.current, Mode.NORMAL)

    def test_subscribe_notifies_only_on_change(self) -> None:
        events = []
        self.sm.subscribe(events.append)
        self.sm.set_mode(Mode.NORMAL, reason="noop")
        self.assertEqual(len(events), 0)
        self.sm.set_mode(Mode.REMOTE, reason="tray")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].current, Mode.REMOTE)
        self.assertEqual(events[0].reason, "tray")


if __name__ == "__main__":
    unittest.main()
