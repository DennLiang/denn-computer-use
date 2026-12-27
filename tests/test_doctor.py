import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from denn_computer_use.cli import main
from denn_computer_use.doctor import (
    FAIL,
    OK,
    WARN,
    check_env,
    check_python,
    check_state,
    format_report,
    run_doctor,
)


def _ok():
    return {"name": "alpha", "status": OK, "detail": "fine"}


def _warn():
    return {"name": "beta", "status": WARN, "detail": "optional thing missing", "hint": "fix beta"}


def _fail():
    return {"name": "gamma", "status": FAIL, "detail": "required thing failed", "hint": "fix gamma"}


def _boom():
    raise RuntimeError("kaboom")


class DoctorReportTests(unittest.TestCase):
    def test_run_doctor_summarises_and_isolates_failures(self):
        report = run_doctor([_ok, _warn, _fail, _boom])
        self.assertFalse(report["healthy"])
        self.assertEqual(report["summary"], {OK: 1, WARN: 1, FAIL: 2})
        self.assertEqual([c["name"] for c in report["checks"]], ["alpha", "beta", "gamma", "boom"])
        self.assertEqual(report["checks"][-1]["status"], FAIL)
        self.assertIn("kaboom", report["checks"][-1]["detail"])

    def test_run_doctor_healthy_when_no_failures(self):
        report = run_doctor([_ok, _warn])
        self.assertTrue(report["healthy"])
        self.assertEqual(report["summary"], {OK: 1, WARN: 1, FAIL: 0})

    def test_format_report_shows_statuses_hints_and_result(self):
        text = format_report(run_doctor([_ok, _warn, _fail]))
        self.assertIn("[ok] alpha: fine", text)
        self.assertIn("[warn] beta: optional thing missing", text)
        self.assertIn("hint: fix beta", text)
        self.assertIn("[fail] gamma: required thing failed", text)
        self.assertIn("result: 1 failed, 1 warning(s), 1 ok", text)

    def test_format_report_healthy(self):
        text = format_report(run_doctor([_ok]))
        self.assertIn("all required checks passed", text)


class DoctorCliTests(unittest.TestCase):
    def _healthy_report(self):
        return {"version": "0.1.1", "healthy": True,
                "summary": {OK: 1, WARN: 0, FAIL: 0},
                "checks": [{"name": "alpha", "status": OK, "detail": "fine", "hint": ""}]}

    def _failed_report(self):
        return {"version": "0.1.1", "healthy": False,
                "summary": {OK: 0, WARN: 0, FAIL: 1},
                "checks": [{"name": "gamma", "status": FAIL, "detail": "broken", "hint": "fix gamma"}]}

    def test_doctor_human_output(self):
        buf = io.StringIO()
        with mock.patch("denn_computer_use.doctor.run_doctor", return_value=self._healthy_report()):
            with contextlib.redirect_stdout(buf):
                code = main(["doctor"])
        self.assertEqual(code, 0)
        self.assertIn("[ok] alpha: fine", buf.getvalue())

    def test_doctor_json_healthy(self):
        buf = io.StringIO()
        with mock.patch("denn_computer_use.doctor.run_doctor", return_value=self._healthy_report()):
            with contextlib.redirect_stdout(buf):
                code = main(["doctor", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["command"], "doctor")
        self.assertTrue(payload["data"]["healthy"])

    def test_doctor_json_failure_exit_code_and_error(self):
        buf = io.StringIO()
        with mock.patch("denn_computer_use.doctor.run_doctor", return_value=self._failed_report()):
            with contextlib.redirect_stdout(buf):
                code = main(["doctor", "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "DOCTOR_FAILED")
        self.assertEqual(payload["error"]["details"]["failed"], ["gamma"])
        self.assertIn("data", payload)


class DoctorCheckTests(unittest.TestCase):
    def test_check_python_passes_on_supported_python(self):
        result = check_python()
        self.assertEqual(result["status"], OK)
        self.assertIn("Python", result["detail"])

    def test_check_env_rejects_unknown_backend(self):
        with mock.patch.dict(os.environ, {"DENN_BACKEND": "nope"}, clear=False):
            result = check_env()
        self.assertEqual(result["status"], FAIL)
        self.assertIn("nope", result["detail"])

    def test_check_env_accepts_known_backend(self):
        with mock.patch.dict(os.environ, {"DENN_BACKEND": "uia"}, clear=False):
            result = check_env()
        self.assertEqual(result["status"], OK)
        self.assertIn("DENN_BACKEND=uia", result["detail"])

    def test_check_state_warns_when_paused(self):
        from denn_computer_use import control
        tmp = tempfile.mkdtemp(prefix="denn-doctor-")
        old = os.environ.get("DENN_STATE_DIR")
        os.environ["DENN_STATE_DIR"] = tmp
        try:
            control.set_paused(True, by="user:cli", reason="meeting")
            result = check_state()
            self.assertEqual(result["status"], WARN)
            self.assertIn("paused", result["detail"])
            self.assertIn("meeting", result["detail"])
        finally:
            if old is None:
                os.environ.pop("DENN_STATE_DIR", None)
            else:
                os.environ["DENN_STATE_DIR"] = old
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()