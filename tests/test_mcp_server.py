import io
import json
import unittest

from denn_computer_use.backends.fake import FakeBackend
from denn_computer_use.hud import RecordingHud
from denn_computer_use.mcp_server import McpServer, serve_stdio
from denn_computer_use.session import Session


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.hud = RecordingHud()
        self.session = Session(FakeBackend(), hud=self.hud)
        self.server = McpServer(self.session, backend_name="fake", hud_enabled=True)

    def _rpc(self, method, params=None, request_id=1):
        message = {"jsonrpc": "2.0", "method": method}
        if request_id is not None:
            message["id"] = request_id
        if params is not None:
            message["params"] = params
        return self.server.handle(message)

    def _call(self, name, arguments=None):
        result = self._rpc("tools/call", {"name": name, "arguments": arguments or {}})
        content = result["result"]["content"][0]["text"]
        return content, result["result"]["isError"]

    def test_initialize_and_ping(self):
        reply = self._rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}})
        self.assertEqual(reply["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(reply["result"]["serverInfo"]["name"], "denn-computer-use")
        self.assertIn("tools", reply["result"]["capabilities"])
        self.assertIsNone(self._rpc("notifications/initialized", request_id=None))
        self.assertEqual(self._rpc("ping"), {"jsonrpc": "2.0", "id": 1, "result": {}})

    def test_tools_list(self):
        reply = self._rpc("tools/list")
        tools = {tool["name"]: tool for tool in reply["result"]["tools"]}
        self.assertEqual(set(tools), {"status", "list_windows", "snapshot", "act"})
        self.assertTrue(tools["snapshot"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["list_windows"]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["act"]["annotations"]["readOnlyHint"])
        self.assertIn("kind", tools["act"]["inputSchema"]["properties"])

    def test_status_before_snapshot(self):
        text, is_error = self._call("status")
        self.assertFalse(is_error)
        self.assertIn("backend: fake", text)
        self.assertIn("snapshot: none", text)

    def test_list_windows_and_filter(self):
        text, is_error = self._call("list_windows")
        self.assertFalse(is_error)
        self.assertIn("windows=2", text)
        self.assertIn("Demo Notes", text)
        text, _ = self._call("list_windows", {"app": "calc"})
        self.assertIn("windows=1", text)
        self.assertIn("Calculator", text)

    def test_snapshot_then_act_then_stale_ref(self):
        text, is_error = self._call("snapshot", {"app": "Demo Notes"})
        self.assertFalse(is_error)
        self.assertIn("surface=fake", text)
        self.assertIn('[e2] edit "Note"', text)
        self.assertIn('[e3] button "Save"', text)
        first_id = self.session.current.snapshot_id

        text, is_error = self._call("act", {"kind": "set_value", "ref": "@%s:e2" % first_id, "text": "buy milk"})
        self.assertFalse(is_error, text)
        self.assertIn("ok: set_value", text)
        self.assertIn('value "" -> "buy milk"', text)
        self.assertIn("snapshot:", text)
        # act refreshed the snapshot: the old ref must now be rejected
        text, is_error = self._call("act", {"kind": "click", "ref": "@%s:e4" % first_id})
        self.assertTrue(is_error)
        self.assertIn("REF_OUT_OF_SNAPSHOT", text)
        self.assertIn("hint:", text)

    def test_act_click_and_unsupported(self):
        self._call("snapshot", {"app": "Demo Notes"})
        text, is_error = self._call("act", {"kind": "click", "ref": "e3"})
        self.assertFalse(is_error, text)
        self.assertIn("ok: click e3", text)
        self.assertIn("invoked Save", text)
        text, is_error = self._call("act", {"kind": "click", "ref": "e5"})
        self.assertTrue(is_error)
        self.assertIn("NOT_SUPPORTED", text)

    def test_wait_and_invalid(self):
        self._call("snapshot", {"app": "Demo Notes"})
        text, is_error = self._call("act", {"kind": "wait", "ms": 10})
        self.assertFalse(is_error, text)
        self.assertIn("waited 10ms", text)
        text, is_error = self._call("act", {"kind": "fly"})
        self.assertTrue(is_error)
        self.assertIn("INVALID_ARGS", text)
        text, is_error = self._call("nope")
        self.assertTrue(is_error)
        self.assertIn("unknown tool", text)

    def test_unknown_method(self):
        reply = self._rpc("resources/list", request_id=7)
        self.assertEqual(reply["error"]["code"], -32601)
        self.assertEqual(reply["id"], 7)

    def test_serve_stdio_roundtrip(self):
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "snapshot", "arguments": {"app": "Demo Notes"}}},
        ]
        raw_in = io.BytesIO("\n".join(json.dumps(item) for item in lines).encode("utf-8") + b"\n")
        raw_out = io.BytesIO()
        serve_stdio(self.server, stdin=raw_in, stdout=raw_out)
        replies = [json.loads(line) for line in raw_out.getvalue().decode("utf-8").splitlines() if line.strip()]
        self.assertEqual([item["id"] for item in replies], [1, 2])
        self.assertIn("[e1] window", replies[1]["result"]["content"][0]["text"])
        self.assertFalse(replies[1]["result"]["isError"])

    def test_parse_error_line(self):
        raw_in = io.BytesIO(b"not json\n")
        raw_out = io.BytesIO()
        serve_stdio(self.server, stdin=raw_in, stdout=raw_out)
        reply = json.loads(raw_out.getvalue().decode("utf-8").strip())
        self.assertEqual(reply["error"]["code"], -32700)


if __name__ == "__main__":
    unittest.main()