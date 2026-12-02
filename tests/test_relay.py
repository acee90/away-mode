import io
import json
import socket
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from away_mode.display import MockDisplayBackend
from away_mode.power import MockPowerManager
from away_mode.qr import encode_qr_matrix, render_qr_ansi
from away_mode.relay import (
    DeviceIdentity,
    RelayAgent,
    _build_ws_frame,
    _read_ws_frame,
    load_or_create_identity,
    request_pairing_code,
)
from away_mode.state import Mode, StateManager


class TestRelayClient(unittest.TestCase):
    def test_identity_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "device.json"
            ident1 = load_or_create_identity(path)
            ident2 = load_or_create_identity(path)
            self.assertEqual(ident1, ident2)
            self.assertTrue(len(ident1.device_id) >= 16)
            self.assertTrue(len(ident1.device_secret) >= 32)

    def test_ws_frame_roundtrip(self) -> None:
        # Build a masked client frame and verify we can unmask & read it
        s1, s2 = socket.socketpair()
        try:
            s1.sendall(_build_ws_frame(0x1, b'{"type":"state","mode":"REMOTE"}'))
            opcode, payload = _read_ws_frame(s2)
            self.assertEqual(opcode, 0x1)
            self.assertEqual(json.loads(payload.decode("utf-8"))["mode"], "REMOTE")
        finally:
            s1.close()
            s2.close()

    def test_relay_agent_command_dispatch(self) -> None:
        sm = StateManager(MockDisplayBackend(), MockPowerManager(), initial_mode=Mode.NORMAL)
        agent = RelayAgent("https://example.workers.dev", sm)
        agent._handle_message(json.dumps({"type": "command", "action": "on"}))
        self.assertEqual(sm.mode, Mode.REMOTE)
        agent._handle_message(json.dumps({"type": "command", "action": "off"}))
        self.assertEqual(sm.mode, Mode.NORMAL)
        agent._handle_message(json.dumps({"type": "command", "action": "toggle"}))
        self.assertEqual(sm.mode, Mode.REMOTE)

        seen = []
        agent.subscribe_status(lambda conn, cnt: seen.append((conn, cnt)))
        agent._handle_message(json.dumps({"type": "clients", "count": 2}))
        self.assertEqual(agent.connected_clients, 2)
        self.assertEqual(seen[-1], (False, 2))

    def test_relay_agent_set_power_profile_dispatch(self) -> None:
        from away_mode.config import PowerConfig
        from away_mode.power import PowerManager

        pm = PowerManager(
            PowerConfig(inhibit_sleep=False, manage_gnome_power=False, remote_power_profile="adaptive"),
            history_db_path=None,
        )
        sm = StateManager(MockDisplayBackend(), pm, initial_mode=Mode.NORMAL)
        agent = RelayAgent("https://example.workers.dev", sm)
        with patch.object(PowerManager, "_power_profile_get", return_value="balanced"):
            agent._handle_message(json.dumps({"type": "command", "action": "set_power_profile", "profile": "power-saver"}))
            self.assertEqual(sm.status()["power"]["profile_mode"], "power-saver")

    @patch("away_mode.relay.socket.gethostname", return_value="workstation-ubuntu")
    @patch("away_mode.relay.urllib.request.urlopen")
    def test_request_pairing_code(self, mock_urlopen, _mock_host) -> None:
        resp_mock = io.BytesIO(
            json.dumps(
                {
                    "code": "482-910",
                    "pair_token": "tok_abc123",
                    "expires_at": 123456,
                    "pair_url": "https://r.dev/pair#tok_abc123",
                }
            ).encode()
        )
        resp_mock.__enter__ = lambda s: s
        resp_mock.__exit__ = lambda s, *a: None
        mock_urlopen.return_value = resp_mock

        res = request_pairing_code("https://r.dev", DeviceIdentity("dev1", "sec1"))
        self.assertEqual(res["code"], "482-910")
        sent_req = mock_urlopen.call_args.args[0]
        sent_body = json.loads(sent_req.data.decode("utf-8"))
        self.assertEqual(sent_body["device_name"], "workstation-ubuntu")

    def test_builtin_qr_generator(self) -> None:
        url = "https://away-mode-relay.outshinelee.workers.dev/"
        matrix = encode_qr_matrix(url)
        self.assertEqual(len(matrix), len(matrix[0]))
        self.assertGreaterEqual(len(matrix), 29)
        # The complete duplicate format word identifies error correction L and mask zero.
        format_bits = [matrix[-1 - i][8] for i in range(7)] + matrix[8][-8:]
        self.assertEqual("".join(map(str, format_bits)), f"{0x77C4:015b}")
        rendered = render_qr_ansi(url)
        self.assertIn("█", rendered)


if __name__ == "__main__":
    unittest.main()
