import os
import shutil
import tempfile
import unittest

from denn_computer_use import control
from denn_computer_use.errors import DennError


class ControlStateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="denn-control-")
        self._old_state = os.environ.get("DENN_STATE_DIR")
        os.environ["DENN_STATE_DIR"] = self._tmp

    def tearDown(self):
        if self._old_state is None:
            os.environ.pop("DENN_STATE_DIR", None)
        else:
            os.environ["DENN_STATE_DIR"] = self._old_state
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_missing_file_is_active(self):
        state = control.read_state()
        self.assertFalse(state["paused"])
        self.assertEqual(control.describe(state), "active")

    def test_pause_resume_roundtrip(self):
        state = control.set_paused(True, by="user:cli", reason="meeting")
        self.assertTrue(state["paused"])
        self.assertEqual(state["by"], "user:cli")
        self.assertEqual(state["reason"], "meeting")
        self.assertIsNone(state["until"])
        text = control.describe(state)
        self.assertIn("paused", text)
        self.assertIn("by=user:cli", text)
        self.assertIn("reason=meeting", text)
        self.assertIn("since=", text)

        # a second reader (another process) sees the same flag
        again = control.read_state()
        self.assertTrue(again["paused"])
        self.assertEqual(again["reason"], "meeting")

        state = control.set_paused(False, by="user:cli")
        self.assertFalse(state["paused"])
        self.assertEqual(control.describe(state), "active")
        self.assertFalse(control.read_state()["paused"])

    def test_timed_pause_expires_on_read(self):
        now = 1000000.0
        control.set_paused(True, by="user:cli", reason="wait a moment", seconds=30, now=now)
        self.assertTrue(control.read_state(now=now + 10)["paused"])
        expired = control.read_state(now=now + 31)
        self.assertFalse(expired["paused"])
        self.assertEqual(expired["by"], "user:cli")  # audit: who paused it
        self.assertIsNone(expired["until"])

    def test_invalid_seconds_rejected(self):
        for bad in (0, -5, 999999):
            with self.assertRaises(DennError) as ctx:
                control.set_paused(True, seconds=bad)
            self.assertEqual(ctx.exception.code.value, "INVALID_ARGS")

    def test_corrupt_file_is_not_paused(self):
        os.makedirs(self._tmp, exist_ok=True)
        with open(control.state_path(), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        state = control.read_state()
        self.assertFalse(state["paused"])
        self.assertEqual(control.describe(state), "active")

    def test_banner_text(self):
        state = control.set_paused(True, by="user:hotkey", reason="team meeting")
        banner = control.banner_text(state)
        self.assertIn("paused", banner)
        self.assertIn("Ctrl+Alt+P", banner)
        self.assertIn("team meeting", banner)
        self.assertIn("Ctrl+Alt+P", control.banner_text({"paused": True}))

    def test_state_file_location(self):
        self.assertEqual(control.state_path(), os.path.join(self._tmp, "control.json"))
        control.set_paused(True, by="x")
        self.assertTrue(os.path.exists(os.path.join(self._tmp, "control.json")))


if __name__ == "__main__":
    unittest.main()