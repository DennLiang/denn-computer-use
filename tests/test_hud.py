import os
import time
import unittest

from denn_computer_use.hud import HudEvent, RecordingHud


class RecordingHudEffectTests(unittest.TestCase):
    def test_records_ripple_and_capture_effects(self):
        hud = RecordingHud()
        hud.ripple(120, 340, "click")
        hud.ripple(121, 341, "keys")
        hud.capture_frame(True)
        self.assertTrue(hud.frame_on)
        hud.flash_capture(350)
        hud.capture_frame(False)
        self.assertFalse(hud.frame_on)
        self.assertEqual(hud.effects, [
            ("ripple", 120, 340, "click"),
            ("ripple", 121, 341, "keys"),
            ("frame", True),
            ("flash", 350),
            ("frame", False),
        ])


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
            hud.emit(HudEvent(kind="mode", mode="控件树 UIA", text="观察 s1 · 3 个节点"))
            self.assertTrue(self._wait(lambda: hud._visible, 1.5))
            hud.emit(HudEvent(kind="result", level="ok", text="✓ click e1"))
            self.assertTrue(self._wait(lambda: not hud._visible, 2.0))

            # Effects: ripples don't crash and clean up; frame toggles on/off.
            hud.ripple(200, 200, "click")
            hud.ripple(260, 220, "keys")
            time.sleep(0.1)
            hud.capture_frame(True)
            self.assertTrue(self._wait(lambda: hud._frame_visible, 1.5))
            time.sleep(0.1)
            self.assertTrue(self._wait(lambda: not hud._ripples, 2.0))
            hud.capture_frame(False)
            self.assertTrue(self._wait(lambda: not hud._frame_visible, 1.5))
        finally:
            hud.close()


if __name__ == "__main__":
    unittest.main()