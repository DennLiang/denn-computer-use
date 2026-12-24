"""Real Windows integration test: drive the Win32 component sandbox via UIA.

Skipped on non-Windows. Opens a small visible sandbox window for a few seconds.
"""
import os
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SANDBOX = os.path.join(ROOT, "tools", "uia_sandbox.py")

if os.name == "nt":
    from denn_computer_use.backends.uia import UiaBackend
    from denn_computer_use.hud import RecordingHud
    from denn_computer_use.session import Session


@unittest.skipUnless(os.name == "nt", "Windows-only UIA integration test")
class UiaSandboxIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", SANDBOX, "--auto-close", "90"],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        deadline = time.time() + 15
        cls.backend = UiaBackend()
        cls.window = None
        while time.time() < deadline:
            for win in cls.backend.list_windows():
                if "组件靶场" in (win.title or ""):
                    cls.window = win
                    break
            if cls.window is not None:
                break
            time.sleep(0.25)
        if cls.window is None:
            cls.proc.kill()
            raise RuntimeError("sandbox window did not appear")
        time.sleep(0.3)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.proc.terminate()
            cls.proc.wait(timeout=3)
        except Exception:
            try:
                cls.proc.kill()
            except Exception:
                pass

    def setUp(self):
        self.hud = RecordingHud()
        self.session = Session(self.backend, hud=self.hud)
        self.session.snapshot(window_id=self.window.window_id)

    # -- helpers ----------------------------------------------------------
    def find(self, role=None, name=None):
        for node in self.session.current.nodes:
            if role is not None and node.role != role:
                continue
            if name is not None and node.name != name:
                continue
            return node
        raise AssertionError("node not found: role=%r name=%r in %r" % (
            role, name, [(n.ref, n.role, n.name) for n in self.session.current.nodes]))

    def status_text(self):
        for node in self.session.current.nodes:
            if node.role == "text" and node.name.startswith("状态："):
                return node.name
        return ""

    # -- tests ------------------------------------------------------------
    def test_01_snapshot_projects_different_components(self):
        snap = self.session.current
        self.assertEqual(snap.surface.value, "uia")
        roles = {node.role for node in snap.nodes}
        for expected in ("window", "text", "edit", "button", "checkbox", "radiobutton", "combobox", "list", "listitem"):
            self.assertIn(expected, roles)
        button = self.find("button", "保存")
        self.assertIn("click", button.actions)
        checkbox = self.find("checkbox", "启用通知")
        self.assertIn("unchecked", checkbox.states)
        self.assertIn("toggle", checkbox.actions)
        self.assertIn("expand", self.find("combobox").actions)

    def test_02_set_value_edit_and_click_save(self):
        edit = self.find("edit")
        result = self.session.act({"kind": "set_value", "ref": edit.ref, "text": "hello UIA"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(self.find("edit").value, "hello UIA")

        result = self.session.act({"kind": "click", "ref": self.find("button", "保存").ref})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(self.status_text(), "状态：已保存 hello UIA")
        labels = [n.name for n in self.session.current.nodes if n.role == "listitem"]
        self.assertIn("已保存：hello UIA", labels)

        # clean up for later tests
        result = self.session.act({"kind": "click", "ref": self.find("button", "清空").ref})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(self.find("edit").value, "")
        self.assertEqual(self.status_text(), "状态：已清空")

    def test_03_checkbox_radio_and_list_select(self):
        result = self.session.act({"kind": "check", "ref": self.find("checkbox", "启用通知").ref})
        self.assertTrue(result.ok, result.error)
        self.assertIn("checked", self.find("checkbox", "启用通知").states)
        self.assertEqual(self.status_text(), "状态：通知已启用")

        result = self.session.act({"kind": "click", "ref": self.find("radiobutton", "模式 B").ref})
        self.assertTrue(result.ok, result.error)
        self.assertIn("selected", self.find("radiobutton", "模式 B").states)
        self.assertEqual(self.status_text(), "状态：模式 B")

        result = self.session.act({"kind": "select", "ref": self.find("listitem", "条目 B").ref})
        self.assertTrue(result.ok, result.error)
        self.assertIn("selected", self.find("listitem", "条目 B").states)

    def test_04_combobox_expand_select_and_set_value(self):
        combo = self.find("combobox")
        initial = combo.value
        self.assertIn(initial, ("低", "中", "高"))
        result = self.session.act({"kind": "expand", "ref": combo.ref})
        self.assertTrue(result.ok, result.error)
        self.assertIn("expanded", self.find("combobox").states)
        option = self.find("listitem", "高")
        result = self.session.act({"kind": "select", "ref": option.ref})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(self.find("combobox").value, "高")

        result = self.session.act({"kind": "set_value", "ref": self.find("combobox").ref, "text": "中"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(self.find("combobox").value, "中")

    def test_05_type_text_and_old_ref_rejected(self):
        edit = self.find("edit")
        old_sid = self.session.current.snapshot_id
        # 清空输入框后走真实键盘输入（SendInput）写入文本
        result = self.session.act({"kind": "click", "ref": self.find("button", "清空").ref})
        self.assertTrue(result.ok, result.error)
        result = self.session.act({"kind": "type", "ref": self.find("edit").ref, "text": "typed via keys"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(self.find("edit").value, "typed via keys")

        stale = self.session.act({"kind": "click", "ref": "@%s:%s" % (old_sid, edit.ref)})
        self.assertFalse(stale.ok)
        self.assertEqual(stale.error.code.value, "REF_OUT_OF_SNAPSHOT")

        result = self.session.act({"kind": "press", "ref": self.find("edit").ref, "keys": ["ctrl", "a"]})
        self.assertTrue(result.ok, result.error)

    def test_06_hud_receives_mode_and_action_events(self):
        kinds = [event.kind for event in self.hud.events]
        self.assertIn("mode", kinds)
        self.assertTrue(any(event.mode == "控件树 UIA" for event in self.hud.events))


if __name__ == "__main__":
    unittest.main()