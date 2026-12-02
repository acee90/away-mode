import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from away_mode.client import AwayModeClient, ClientConfig, ClientError
from away_mode.config import ServerConfig
from away_mode.display import MockDisplayBackend
from away_mode.mcp_server import AwayModeMCPServer
from away_mode.power import MockPowerManager
from away_mode.server import UnixControlServer, WebhookServer
from away_mode.state import Mode, StateManager


class TestClientAndMCP(unittest.TestCase):
    def setUp(self) -> None:
        self.display = MockDisplayBackend()
        self.power = MockPowerManager()
        self.sm = StateManager(self.display, self.power, initial_mode=Mode.NORMAL)

    def test_client_http_transport(self) -> None:
        srv = WebhookServer(ServerConfig(host="127.0.0.1", port=0, token="tok123"), self.sm)
        srv.start()
        try:
            client = AwayModeClient(ClientConfig(url=f"http://127.0.0.1:{srv.port}", token="tok123"))
            self.assertEqual(client.status()["mode"], "NORMAL")
            self.assertEqual(client.on()["mode"], "REMOTE")
            self.assertEqual(client.off()["mode"], "NORMAL")
        finally:
            srv.stop()

    @patch("away_mode.client.subprocess.run")
    def test_client_ssh_transport(self, mock_run) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            ["ssh"], 0, stdout='{"mode": "REMOTE", "changed": true}\n', stderr=""
        )
        client = AwayModeClient(ClientConfig(ssh_target="junhee@home-pc"))
        res = client.on()
        self.assertEqual(res["mode"], "REMOTE")
        mock_run.assert_called_once()
        self.assertEqual(mock_run.call_args.args[0], ["ssh", "junhee@home-pc", "away-mode", "on"])

    def test_mcp_server_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            sock_path = Path(tmpdir) / "away-mode.sock"
            unix_srv = UnixControlServer(sock_path, self.sm)
            unix_srv.start()
            try:
                client = AwayModeClient(ClientConfig(socket_path=sock_path))
                mcp = AwayModeMCPServer(client=client)

                init_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
                self.assertEqual(init_resp["result"]["serverInfo"]["name"], "away-mode")

                list_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
                names = [t["name"] for t in list_resp["result"]["tools"]]
                self.assertEqual(
                    names,
                    [
                        "away_mode_status",
                        "away_mode_on",
                        "away_mode_off",
                        "away_mode_toggle",
                        "away_mode_set_power_profile",
                    ],
                )

                call_on = mcp.handle_request(
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "away_mode_on"}}
                )
                self.assertFalse(call_on["result"]["isError"])
                payload = json.loads(call_on["result"]["content"][0]["text"])
                self.assertEqual(payload["mode"], "REMOTE")

                call_prof = mcp.handle_request(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {"name": "away_mode_set_power_profile", "arguments": {"profile": "power-saver"}},
                    }
                )
                self.assertFalse(call_prof["result"]["isError"])
            finally:
                unix_srv.stop()

    def test_mcp_client_error_returns_is_error_true(self) -> None:
        client = AwayModeClient(ClientConfig(socket_path=Path("/nonexistent/away-mode.sock")))
        mcp = AwayModeMCPServer(client=client)
        resp = mcp.handle_request(
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "away_mode_status"}}
        )
        self.assertTrue(resp["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
