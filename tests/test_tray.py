import unittest

from away_mode.state import Mode
from away_mode.tray import presentation_for_mode


class TestTrayPresentation(unittest.TestCase):
    def test_normal_presentation(self) -> None:
        pres = presentation_for_mode(Mode.NORMAL)
        self.assertEqual(pres.panel_label, "모니터 ON")
        self.assertIn("모니터 ON", pres.status_text)
        self.assertEqual(pres.toggle_text, "모니터 끄기")

    def test_remote_presentation(self) -> None:
        pres = presentation_for_mode(Mode.REMOTE)
        self.assertEqual(pres.panel_label, "모니터 OFF")
        self.assertIn("모니터 OFF", pres.status_text)
        self.assertEqual(pres.toggle_text, "모니터 켜기")


if __name__ == "__main__":
    unittest.main()
