import os
import shutil
import tempfile
import unittest

from denn_computer_use.backends.fake import FakeBackend
from denn_computer_use.errors import DennError, ErrorCode
from denn_computer_use.hud import RecordingHud
from denn_computer_use.ladder import Tier, plan_route, surface_mode_label
from denn_computer_use.models import Surface, WindowInfo
from denn_computer_use.session import Session


class SessionTests(unittest.TestCase):
    def setUp(self):
        self._state_dir = tempfile.mkdtemp(prefix="denn-state-")
        self._old_state = os.environ.get("DENN_STATE_DIR")
        os.environ["DENN_STATE_DIR"] = self._state_dir
        self.session = Session(FakeBackend())
        self.snap = self.session.snapshot(app="demo notes")

    def tearDown(self):
        if self._old_state is None:
            os.environ.pop("DENN_STATE_DIR", None)
        else:
            os.environ["DENN_STATE_DIR"] = self._old_state
        shutil.rmtree(self._state_dir, ignore_errors=True)

    def test_resume_rebinds_saved_window(self):
        self.session.act({"kind": "set_value", "ref": "e2", "text": "draft"})
        old_id = self.session.session_id
        fresh = Session(FakeBackend())
        record, snap = fresh.resume()
        self.assertEqual(record["session_id"], old_id)
        self.assertEqual(fresh.session_id, old_id)
        self.assertEqual(snap.window_id, "demo-notes")
        self.assertNotEqual(snap.snapshot_id, record["snapshot_id"])
        self.assertIn("set_value", record["last_action"])
        with self.assertRaises(DennError) as ctx:
            fresh.resume("c-doesnotexist")
        self.assertEqual(ctx.exception.code, ErrorCode.NOT_FOUND)

    def test_snapshot_stamps_id_and_nodes(self):
        self.assertTrue(self.snap.snapshot_id.startswith("s"))
        self.assertEqual(len(self.snap.snapshot_id), 9)
        self.assertEqual(self.snap.window_id, "demo-notes")
        self.assertEqual([n.ref for n in self.snap.nodes], ["e1", "e2", "e3", "e4", "e5"])

    def test_bare_and_qualified_refs(self):
        self.assertEqual(self.session.resolve("e2").role, "edit")
        qualified = "@%s:e2" % self.snap.snapshot_id
        self.assertEqual(self.session.resolve(qualified).ref, "e2")

    def test_unknown_ref(self):
        with self.assertRaises(DennError) as ctx:
            self.session.resolve("e99")
        self.assertEqual(ctx.exception.code, ErrorCode.NOT_FOUND)

    def test_set_value_and_diff(self):
        result = self.session.act({"kind": "set_value", "ref": "e2", "text": "buy milk"})
        self.assertTrue(result.ok)
        self.assertNotEqual(result.snapshot_id, self.snap.snapshot_id)
        changed = {c.key: c.fields for c in result.diff.changed}
        self.assertEqual(changed["note-edit"]["value"], ("", "buy milk"))
        self.assertEqual(changed["status-text"]["name"], ("Ready", "Unsaved changes"))
        self.assertEqual(self.session.current.lookup("e2").value, "buy milk")

    def test_old_snapshot_ref_is_refused(self):
        first = self.snap
        self.session.act({"kind": "set_value", "ref": "e2", "text": "x"})
        result = self.session.act({"kind": "click", "ref": "@%s:e3" % first.snapshot_id})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, ErrorCode.REF_OUT_OF_SNAPSHOT)
        # Save was not pressed, state unchanged
        self.assertEqual(self.session.current.lookup("e5").name, "Unsaved changes")

    def test_unsupported_action(self):
        result = self.session.act({"kind": "click", "ref": "e5"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, ErrorCode.NOT_SUPPORTED)

    def test_click_save_and_clear(self):
        self.session.act({"kind": "set_value", "ref": "e2", "text": "hello"})
        saved = self.session.act({"kind": "click", "ref": "e3"})
        self.assertTrue(saved.ok)
        self.assertEqual(self.session.current.lookup("e5").name, "Saved")
        cleared = self.session.act({"kind": "click", "ref": "e4"})
        self.assertTrue(cleared.ok)
        self.assertEqual(self.session.current.lookup("e2").value, "")
        self.assertEqual(self.session.current.lookup("e5").name, "Ready")

    def test_wait_needs_no_ref(self):
        result = self.session.act({"kind": "wait", "ms": 1})
        self.assertTrue(result.ok)
        self.assertIn("waited 1ms", result.effects[0])

    def test_ambiguous_windows(self):
        backend = FakeBackend([
            WindowInfo(window_id="w1", app="Same", surface=Surface.FAKE),
            WindowInfo(window_id="w2", app="Same", surface=Surface.FAKE),
        ])
        with self.assertRaises(DennError) as ctx:
            Session(backend).snapshot(app="same")
        self.assertEqual(ctx.exception.code, ErrorCode.AMBIGUOUS_TARGET)

    def test_snapshot_requires_target_when_multiple(self):
        with self.assertRaises(DennError) as ctx:
            Session(FakeBackend()).snapshot()
        self.assertEqual(ctx.exception.code, ErrorCode.AMBIGUOUS_TARGET)

    def test_invalid_action_kind_raises(self):
        with self.assertRaises(DennError) as ctx:
            self.session.act({"kind": "nope"})
        self.assertEqual(ctx.exception.code, ErrorCode.INVALID_ARGS)


class SessionHudTests(unittest.TestCase):
    def test_hud_receives_mode_action_and_result(self):
        hud = RecordingHud()
        session = Session(FakeBackend(), hud=hud)
        session.snapshot(app="Demo Notes")
        result = session.act({"kind": "set_value", "ref": "e2", "text": "hi"})
        self.assertTrue(result.ok)
        self.assertEqual([e.kind for e in hud.events], ["mode", "action", "result"])
        self.assertEqual(hud.events[0].mode, "Demo Fake")
        self.assertEqual(hud.events[1].level, "info")
        self.assertEqual(hud.events[2].level, "ok")
        self.assertIn("set_value", hud.events[1].text)
        self.assertIn("✓", hud.events[2].text)

    def test_hud_level_error_on_refusal(self):
        hud = RecordingHud()
        session = Session(FakeBackend(), hud=hud)
        session.snapshot(app="Demo Notes")
        session.act({"kind": "click", "ref": "e5"})
        self.assertEqual([e.kind for e in hud.events], ["mode", "action", "result"])
        self.assertEqual(hud.events[-1].level, "error")
        self.assertIn("NOT_SUPPORTED", hud.events[-1].text)


class LadderTests(unittest.TestCase):
    def test_surface_labels(self):
        self.assertEqual(surface_mode_label(Surface.UIA), "UIA tree")
        self.assertEqual(surface_mode_label(Surface.CDP), "CDP tree")

    def test_uia_route(self):
        route = plan_route(WindowInfo(window_id="w", surface=Surface.UIA))
        self.assertEqual(route.primary, Tier.SEMANTIC)
        self.assertEqual(route.fallbacks, (Tier.WINDOW_MESSAGE, Tier.VISION, Tier.REFUSE))

    def test_cdp_route_is_semantic(self):
        route = plan_route(WindowInfo(window_id="w", surface=Surface.CDP))
        self.assertEqual(route.primary, Tier.SEMANTIC)
        self.assertEqual(route.fallbacks[-1], Tier.REFUSE)

    def test_vision_route(self):
        route = plan_route(WindowInfo(window_id="w", surface=Surface.VISION))
        self.assertEqual(route.primary, Tier.VISION)
        self.assertEqual(route.fallbacks, (Tier.REFUSE,))


if __name__ == "__main__":
    unittest.main()