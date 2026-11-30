import unittest

from away_mode.state import Mode
from away_mode.tray import presentation_for_mode


class TestTrayPresentation(unittest.TestCase):
    def test_normal_presentation(self) -> None:
        pres = presentation_for_mode(Mode.NORMAL)
        self.assertEqual(pres.panel_label, "NORMAL")
        self.assertIn("NORMAL", pres.status_text)
        self.assertIn("켜기", pres.toggle_text)

    def test_remote_presentation(self) -> None:
        pres = presentation_for_mode(Mode.REMOTE)
        self.assertEqual(pres.panel_label, "REMOTE")
        self.assertIn("REMOTE", pres.status_text)
        self.assertIn("끄기", pres.toggle_text)


if __name__ == "__main__":
    unittest.main()
