import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from denn_computer_use.cli import main


class CliTests(unittest.TestCase):
    def test_snapshot_json(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["snapshot", "--app", "Demo Notes", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["command"], "snapshot")
        self.assertEqual(payload["data"]["window_id"], "demo-notes")
        self.assertEqual(len(payload["data"]["nodes"]), 5)
        self.assertTrue(payload["data"]["snapshot_id"].startswith("s"))

    def test_demo_human(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["demo"])
        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn("Demo Notes", out)
        self.assertIn("REF_OUT_OF_SNAPSHOT", out)
        self.assertIn("NOT_SUPPORTED", out)

    def test_demo_json(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["demo", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertGreaterEqual(len(payload["data"]["steps"]), 6)

    def test_unknown_backend(self):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["snapshot", "--backend", "nope"])
        self.assertEqual(code, 1)

    def test_backends(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["backends", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(buf.getvalue())["data"]
        self.assertEqual(data["backends"][0]["name"], "fake")
        self.assertTrue(data["backends"][0]["available"])

    def test_pause_and_resume_commands(self):
        from denn_computer_use import control

        tmp = tempfile.mkdtemp(prefix="denn-cli-")
        old = os.environ.get("DENN_STATE_DIR")
        os.environ["DENN_STATE_DIR"] = tmp
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main(["pause", "--reason", "meeting", "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["data"]["paused"])
            self.assertEqual(payload["data"]["reason"], "meeting")
            self.assertEqual(payload["data"]["by"], "user:cli")
            self.assertTrue(control.read_state()["paused"])

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main(["resume"])
            self.assertEqual(code, 0)
            self.assertIn("resume: active", buf.getvalue())
            self.assertFalse(control.read_state()["paused"])

            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = main(["pause", "--seconds", "0"])
            self.assertEqual(code, 1)
            self.assertIn("INVALID_ARGS", err.getvalue())
        finally:
            if old is None:
                os.environ.pop("DENN_STATE_DIR", None)
            else:
                os.environ["DENN_STATE_DIR"] = old
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()