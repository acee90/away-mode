import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from away_mode.config import ServerConfig
from away_mode.display import MockDisplayBackend
from away_mode.power import MockPowerManager
from away_mode.server import UnixControlServer, WebhookServer, is_ip_allowed, send_unix_command
from away_mode.state import Mode, StateManager


class TestServer(unittest.TestCase):
    def setUp(self) -> None:
        self.display = MockDisplayBackend()
        self.power = MockPowerManager()
        self.sm = StateManager(self.display, self.power, initial_mode=Mode.NORMAL)
        self.cfg = ServerConfig(
            host="127.0.0.1",
            port=0,  # Ephemeral port
            token="super-secret-token",
        )
        self.srv = WebhookServer(self.cfg, self.sm)
        self.srv.start()
        self.base_url = f"http://127.0.0.1:{self.srv.port}"

    def tearDown(self) -> None:
        self.srv.stop()

    def _req(self, path: str, method: str = "GET", headers: dict | None = None, body: bytes | None = None):
        req = urllib.request.Request(f"{self.base_url}{path}", method=method, headers=headers or {}, data=body)
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_ip_allowlist(self) -> None:
        cidrs = ["127.0.0.0/8", "100.64.0.0/10"]
        self.assertTrue(is_ip_allowed("127.0.0.1", cidrs))
        self.assertTrue(is_ip_allowed("::ffff:127.0.0.1", cidrs))
        self.assertTrue(is_ip_allowed("100.80.12.34", cidrs))
        self.assertFalse(is_ip_allowed("8.8.8.8", cidrs))

    def test_webhook_requires_valid_token(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/webhook?state=on", method="POST")
        self.assertEqual(ctx.exception.code, 401)

        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            self._req("/webhook?state=on", method="POST", headers={"X-Token": "wrong"})
        self.assertEqual(ctx2.exception.code, 401)

    def test_webhook_on_and_off(self) -> None:
        status, data = self._req("/webhook?state=on", method="POST", headers={"X-Token": "super-secret-token"})
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "REMOTE")
        self.assertEqual(self.sm.mode, Mode.REMOTE)

        # JSON body off
        status2, data2 = self._req(
            "/webhook",
            method="POST",
            headers={"X-Token": "super-secret-token", "Content-Type": "application/json"},
            body=b'{"state": "off"}',
        )
        self.assertEqual(status2, 200)
        self.assertEqual(data2["mode"], "NORMAL")
        self.assertEqual(self.sm.mode, Mode.NORMAL)

    def test_local_status_and_state(self) -> None:
        status, data = self._req("/status", method="GET")
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "NORMAL")

        status2, data2 = self._req("/state?state=on", method="POST")
        self.assertEqual(status2, 200)
        self.assertEqual(data2["mode"], "REMOTE")

    def test_unix_socket_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            sock_path = Path(tmpdir) / "away-mode.sock"
            unix_srv = UnixControlServer(sock_path, self.sm)
            unix_srv.start()
            try:
                res_status = send_unix_command(sock_path, "status")
                self.assertEqual(res_status["mode"], "NORMAL")

                res_on = send_unix_command(sock_path, "on")
                self.assertEqual(res_on["mode"], "REMOTE")
                self.assertTrue(res_on["changed"])

                res_toggle = send_unix_command(sock_path, "toggle")
                self.assertEqual(res_toggle["mode"], "NORMAL")

                res_invalid = send_unix_command(sock_path, "bad_cmd")
                self.assertEqual(res_invalid["error"], "invalid_action")
            finally:
                unix_srv.stop()


if __name__ == "__main__":
    unittest.main()
