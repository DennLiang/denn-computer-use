import os
import time
import unittest
from unittest import mock

from denn_computer_use.hud import ACCENT_PALETTE, HudEvent, RecordingHud, resolve_identity


class RecordingHudEffectTests(unittest.TestCase):
    def test_records_ripple_and_capture_effects(self):
        hud = RecordingHud()
        hud.ripple(120, 340, "click")
        hud.ripple(121, 341, "keys")
        hud.keycap("Ctrl + S", "keys", 100, 200)
        hud.highlight((10, 20, 300, 40), kind="click", label="Save")
        hud.capture_frame(True)
        self.assertTrue(hud.frame_on)
        hud.flash_capture(350)
        hud.capture_frame(False)
        self.assertFalse(hud.frame_on)
        self.assertEqual(hud.effects, [
            ("ripple", 120, 340, "click"),
            ("ripple", 121, 341, "keys"),
            ("keycap", "keys", "Ctrl + S"),
            ("highlight", 10, 20, 300, 40, "click"),
            ("frame", True),
            ("flash", 350),
            ("frame", False),
        ])

    def test_records_pause_banner(self):
        hud = RecordingHud()
        hud.set_paused(True, "⏸ Desktop control paused · press Ctrl+Alt+P to resume")
        self.assertTrue(hud.paused)
        hud.set_paused(False)
        self.assertFalse(hud.paused)
        self.assertEqual(hud.effects, [
            ("paused", True, "⏸ Desktop control paused · press Ctrl+Alt+P to resume"),
            ("paused", False, ""),
        ])

    def test_identity_label_and_accent(self):
        label, accent = resolve_identity("c552d773")
        self.assertEqual(label, "#d773")
        self.assertIn(accent, ACCENT_PALETTE)
        self.assertEqual(resolve_identity("c552d773")[1], accent)
        label, accent = resolve_identity("c552d773", label="vdesk:8901", accent="#ff00aa")
        self.assertEqual((label, accent), ("vdesk:8901", "#ff00aa"))
        with mock.patch.dict(os.environ, {"VDESK_NAME": "alpha", "VDESK_PORT": "8910"}, clear=False):
            os.environ.pop("DENN_HUD_LABEL", None)
            self.assertEqual(resolve_identity("c552d773")[0], "vdesk:alpha(8910)")


class InputObserverTests(unittest.TestCase):
    def test_observer_receives_real_input_only_when_registered(self):
        try:
            from denn_computer_use.backends import _win32
        except Exception as exc:  # pragma: no cover - non-Windows
            self.skipTest("win32 helpers unavailable: %s" % exc)
        seen = []
        old = getattr(_win32, "_INPUT_OBSERVER", None)
        try:
            _win32.set_input_observer(lambda kind, x, y: seen.append((kind, x, y)))
            _win32._observe_input("click", 12, 34)
            self.assertEqual(seen, [("click", 12, 34)])

            # A broken observer must never break real input.
            def boom(kind, x, y):
                raise RuntimeError("boom")
            _win32.set_input_observer(boom)
            _win32._observe_input("click", 1, 2)  # swallowed

            _win32.set_input_observer(None)
            _win32._observe_input("click", 5, 6)
            self.assertEqual(seen, [("click", 12, 34)])
        finally:
            _win32.set_input_observer(old)

    def test_key_observer_labels_and_cleanup(self):
        try:
            from denn_computer_use.backends import _win32
        except Exception as exc:  # pragma: no cover - non-Windows
            self.skipTest("win32 helpers unavailable: %s" % exc)
        self.assertEqual(_win32.keys_display(["ctrl", "s"]), "Ctrl + S")
        self.assertEqual(_win32.keys_display("enter"), "Enter")
        self.assertIn("hello ⏎ world", _win32.typing_display("hello\nworld"))
        seen = []
        old = getattr(_win32, "_KEY_OBSERVER", None)
        try:
            _win32.set_key_observer(lambda kind, label, x, y: seen.append((kind, label)))
            _win32._observe_key("keys", "Ctrl + S")
            _win32._observe_key("typing", '"hi" · 2 chars')
            self.assertEqual(seen, [("keys", "Ctrl + S"), ("typing", '"hi" · 2 chars')])

            def boom(kind, label, x, y):
                raise RuntimeError("boom")
            _win32.set_key_observer(boom)
            _win32._observe_key("keys", "Enter")  # swallowed
            _win32.set_key_observer(None)
            _win32._observe_key("keys", "Tab")
            self.assertEqual(len(seen), 2)
        finally:
            _win32.set_key_observer(old)


@unittest.skipUnless(
    os.name == "nt" and os.environ.get("DENN_TEST_GUI") == "1",
    "set DENN_TEST_GUI=1 to run the Tk HUD integration test",
)
class TkHudLifecycleTests(unittest.TestCase):
    def _wait(self, predicate, timeout=2.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.03)
        return predicate()

    def test_hidden_until_event_then_auto_hides(self):
        from denn_computer_use.hud import TkHud
        hud = TkHud(linger_ms=300)
        try:
            time.sleep(0.15)
            self.assertFalse(hud._visible)
            hud.emit(HudEvent(kind="mode", mode="UIA tree", text="snapshot s1 · 3 nodes"))
            self.assertTrue(self._wait(lambda: hud._visible, 1.5))
            hud.emit(HudEvent(kind="result", level="ok", text="✓ click e1"))
            self.assertTrue(self._wait(lambda: not hud._visible, 2.0))

            # Effects: ripples, keycaps, highlight, glow don't crash and clean
            # up; frame toggles on/off with a soft fade.
            hud.ripple(200, 200, "click")
            hud.ripple(260, 220, "keys")
            hud.keycap("Ctrl + S", "keys", 260, 220)
            hud.keycap('"hello" · 5 chars', "typing", 260, 260)
            hud.highlight((220, 180, 220, 40), kind="click", label="Save")
            time.sleep(0.1)
            self.assertTrue(self._wait(lambda: hud._glow_alpha > 0.15, 2.0))
            hud.capture_frame(True)
            self.assertTrue(self._wait(lambda: hud._frame_visible and hud._frame_alpha > 0.5, 1.5))
            time.sleep(0.1)
            self.assertTrue(self._wait(lambda: not hud._ripples, 2.0))
            hud.capture_frame(False)
            self.assertTrue(self._wait(lambda: not hud._frame_visible, 1.5))
            self.assertTrue(self._wait(lambda: hud._frame_alpha <= 0.02, 1.5))
            # Let the active linger expire: panel hides and glow fades away.
            hud.emit(HudEvent(kind="result", level="ok", text="✓ click e1"))
            self.assertTrue(self._wait(lambda: not hud._visible, 2.0))
            self.assertTrue(self._wait(lambda: hud._glow_alpha <= 0.02, 2.0))
            self.assertIsNone(hud._effect_error)
            self.assertIsNone(hud._pump_error)
        finally:
            hud.close()

    def test_pause_banner_stays_visible_until_resumed(self):
        from denn_computer_use.hud import TkHud, HudEvent
        hud = TkHud(linger_ms=300)
        try:
            # First drive the HUD so the rainbow edge glow is active.
            hud.emit(HudEvent(kind="mode", mode="UIA tree", text="snapshot s1 · 3 nodes"))
            self.assertTrue(self._wait(lambda: hud._glow_alpha > 0.15, 2.0))
            hud.set_paused(True, "⏸ Desktop control paused · press Ctrl+Alt+P to resume")
            self.assertTrue(self._wait(lambda: hud._visible and hud._paused, 1.5))
            # Paused means AI is waiting/idle: the rainbow driving border
            # must fade away even though the amber pause panel stays visible.
            self.assertTrue(self._wait(lambda: hud._glow_alpha <= 0.02, 2.0))
            time.sleep(0.9)  # > linger_ms: panel must stay visible while paused
            self.assertTrue(hud._visible)
            hud.set_paused(False)
            self.assertTrue(self._wait(lambda: hud._glow_alpha > 0.15, 2.0))
            self.assertTrue(self._wait(lambda: not hud._visible, 2.5))
            self.assertTrue(self._wait(lambda: hud._glow_alpha <= 0.02, 2.0))
            self.assertIsNone(hud._effect_error)
        finally:
            hud.close()


if __name__ == "__main__":
    unittest.main()