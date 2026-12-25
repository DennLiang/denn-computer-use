import os
import shutil
import tempfile
import unittest

from denn_computer_use.backends.fake import FakeBackend
from denn_computer_use.errors import DennError, ErrorCode
from denn_computer_use.hud import RecordingHud
from denn_computer_use.models import Surface, WindowInfo
from denn_computer_use.session import Session


class _StaleOnActBackend(FakeBackend):
    """FakeBackend variant that raises STALE_REF when acting."""

    def act(self, action, target, snapshot, *, guard=None):
        raise DennError(
            ErrorCode.STALE_REF,
            "target no longer matches live element",
            details={"ref": action.ref},
        )


class RefContractTests(unittest.TestCase):
    def setUp(self):
        self._state_dir = tempfile.mkdtemp(prefix="denn-ref-contract-")
        self._old_state = os.environ.get("DENN_STATE_DIR")
        os.environ["DENN_STATE_DIR"] = self._state_dir

    def tearDown(self):
        if self._old_state is None:
            os.environ.pop("DENN_STATE_DIR", None)
        else:
            os.environ["DENN_STATE_DIR"] = self._old_state
        shutil.rmtree(self._state_dir, ignore_errors=True)

    def test_ref_before_any_snapshot_is_refused(self):
        hud = RecordingHud()
        session = Session(FakeBackend(), hud=hud)
        with self.assertRaises(DennError) as resolve_ctx:
            session.resolve("e1")
        self.assertEqual(resolve_ctx.exception.code, ErrorCode.REF_OUT_OF_SNAPSHOT)
        self.assertIn("no snapshot yet", resolve_ctx.exception.message)

        with self.assertRaises(DennError) as act_ctx:
            session.act({"kind": "click", "ref": "e1"})
        self.assertEqual(act_ctx.exception.code, ErrorCode.REF_OUT_OF_SNAPSHOT)
        self.assertIn("no snapshot yet", act_ctx.exception.message)
        self.assertIsNone(session.current)
        self.assertEqual(hud.events, [])

    def test_old_snapshot_ref_rejected_after_new_snapshot(self):
        hud = RecordingHud()
        session = Session(FakeBackend(), hud=hud)
        first = session.snapshot(app="Demo Notes")
        second = session.snapshot(app="Demo Notes")
        self.assertNotEqual(first.snapshot_id, second.snapshot_id)

        qualified_old = "@%s:e3" % first.snapshot_id
        # resolve() for inspection still reads history, while for_act=True rejects it.
        self.assertEqual(session.resolve(qualified_old).ref, "e3")
        with self.assertRaises(DennError) as ctx:
            session.resolve(qualified_old, for_act=True)
        self.assertEqual(ctx.exception.code, ErrorCode.REF_OUT_OF_SNAPSHOT)
        self.assertIn(first.snapshot_id, ctx.exception.message)
        self.assertIn(second.snapshot_id, ctx.exception.message)

        # act() returns a refusal result and leaves snapshot/HUD state intact.
        result = session.act({"kind": "click", "ref": qualified_old})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, ErrorCode.REF_OUT_OF_SNAPSHOT)
        self.assertEqual(result.snapshot_id, second.snapshot_id)
        self.assertIn(first.snapshot_id, result.error.message)
        self.assertEqual(session.current.snapshot_id, second.snapshot_id)
        self.assertEqual(session.current.lookup("e5").name, "Ready")
        self.assertEqual(hud.events[-1].kind, "result")
        self.assertEqual(hud.events[-1].level, "error")
        self.assertIn("REF_OUT_OF_SNAPSHOT", hud.events[-1].text)

    def test_evicted_snapshot_qualifier_rejected(self):
        session = Session(FakeBackend(), history=1)
        first = session.snapshot(app="Demo Notes")
        second = session.snapshot(app="Demo Notes")
        self.assertNotEqual(first.snapshot_id, second.snapshot_id)

        qualified_evicted = "@%s:e2" % first.snapshot_id
        with self.assertRaises(DennError) as ctx:
            session.resolve(qualified_evicted)
        self.assertEqual(ctx.exception.code, ErrorCode.REF_OUT_OF_SNAPSHOT)
        self.assertIn("no longer in history", ctx.exception.message)
        self.assertEqual(session.current.snapshot_id, second.snapshot_id)

    def test_unknown_ref_returns_not_found_without_corrupting_state(self):
        hud = RecordingHud()
        session = Session(FakeBackend(), hud=hud)
        snap = session.snapshot(app="Demo Notes")
        self.assertEqual(len(hud.events), 1)

        with self.assertRaises(DennError) as ctx:
            session.resolve("e999")
        self.assertEqual(ctx.exception.code, ErrorCode.NOT_FOUND)
        self.assertIn("e999", ctx.exception.message)
        self.assertIn(snap.snapshot_id, ctx.exception.message)

        result = session.act({"kind": "click", "ref": "e999"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, ErrorCode.NOT_FOUND)
        self.assertEqual(result.snapshot_id, snap.snapshot_id)
        self.assertIn("e999", result.error.message)
        self.assertEqual(session.current.snapshot_id, snap.snapshot_id)
        self.assertEqual(session.current.lookup("e2").value, "")
        self.assertEqual([e.kind for e in hud.events], ["mode", "action", "result"])
        self.assertEqual(hud.events[-1].level, "error")
        self.assertIn("NOT_FOUND", hud.events[-1].text)

    def test_stale_ref_during_act_preserves_session_and_hud_state(self):
        hud = RecordingHud()
        session = Session(_StaleOnActBackend(), hud=hud)
        snap = session.snapshot(app="Demo Notes")

        result = session.act({"kind": "click", "ref": "e3"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, ErrorCode.STALE_REF)
        self.assertEqual(result.snapshot_id, snap.snapshot_id)
        self.assertIn("no longer matches", result.error.message)
        self.assertEqual(session.current.snapshot_id, snap.snapshot_id)
        self.assertEqual(session.current.lookup("e5").name, "Ready")
        self.assertEqual([e.kind for e in hud.events], ["mode", "action", "result"])
        self.assertEqual(hud.events[-1].level, "error")
        self.assertIn("STALE_REF", hud.events[-1].text)

    def test_ambiguous_target_with_duplicate_window_names(self):
        backend = FakeBackend([
            WindowInfo(window_id="notes-1", app="Notes", title="Notes", surface=Surface.FAKE),
            WindowInfo(window_id="notes-2", app="Notes", title="Notes", surface=Surface.FAKE),
        ])
        hud = RecordingHud()
        session = Session(backend, hud=hud)

        with self.assertRaises(DennError) as ctx:
            session.snapshot(app="notes")
        self.assertEqual(ctx.exception.code, ErrorCode.AMBIGUOUS_TARGET)
        self.assertIn("matches 2 windows", ctx.exception.message)
        self.assertEqual(ctx.exception.details.get("candidates"), ["notes-1", "notes-2"])
        self.assertIsNone(session.current)
        self.assertEqual(hud.events, [])

        # Disambiguating with window_id succeeds cleanly.
        snap = session.snapshot(window_id="notes-2")
        self.assertEqual(snap.window_id, "notes-2")
        self.assertEqual(session.current.window_id, "notes-2")
        self.assertEqual([e.kind for e in hud.events], ["mode"])


if __name__ == "__main__":
    unittest.main()
