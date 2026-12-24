import os
import time
import unittest

from denn_computer_use import hotkey


class ParseHotkeyTests(unittest.TestCase):
    def test_ctrl_alt_p(self):
        mods, vk = hotkey.parse_hotkey("ctrl+alt+p")
        self.assertEqual(vk, ord("P"))
        self.assertTrue(mods & hotkey.MOD_CONTROL)
        self.assertTrue(mods & hotkey.MOD_ALT)
        self.assertTrue(mods & hotkey.MOD_NOREPEAT)
        self.assertFalse(mods & hotkey.MOD_SHIFT)

    def test_shift_function_key_and_win(self):
        mods, vk = hotkey.parse_hotkey("Shift + Win + F5")
        self.assertEqual(vk, 0x74)
        self.assertTrue(mods & hotkey.MOD_SHIFT)
        self.assertTrue(mods & hotkey.MOD_WIN)

    def test_control_and_super_aliases(self):
        self.assertEqual(hotkey.parse_hotkey("control+d"), hotkey.parse_hotkey("ctrl+d"))
        self.assertEqual(hotkey.parse_hotkey("super+d")[1], ord("D"))

    def test_bad_specs(self):
        for bad in ("", "ctrl", "ctrl+alt+??", "ctrl+nosuchkey", "ctrl+f99"):
            with self.assertRaises(ValueError, msg=bad):
                hotkey.parse_hotkey(bad)

    def test_listener_defaults(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DENN_PAUSE_HOTKEY", None)
            listener = hotkey.HotkeyListener(lambda: None)
        self.assertEqual(listener.candidates, list(hotkey.DEFAULT_CANDIDATES))
        self.assertEqual(listener.spec, "ctrl+alt+p")
        self.assertFalse(listener.registered)
        listener.stop()  # never started: no-op

        explicit = hotkey.HotkeyListener(lambda: None, spec="ctrl+alt+k")
        self.assertEqual(explicit.candidates, ["ctrl+alt+k"])
        self.assertEqual(explicit.spec, "ctrl+alt+k")

        with mock.patch.dict(os.environ, {"DENN_PAUSE_HOTKEY": "shift+alt+p"}, clear=False):
            env_listener = hotkey.HotkeyListener(lambda: None)
        self.assertEqual(env_listener.candidates, ["shift+alt+p"])

    def test_display_hotkey(self):
        self.assertEqual(hotkey.display_hotkey("ctrl+alt+p"), "Ctrl+Alt+P")
        self.assertEqual(hotkey.display_hotkey("ctrl+alt+shift+p"), "Ctrl+Alt+Shift+P")
        self.assertEqual(hotkey.display_hotkey("ctrl+f9"), "Ctrl+F9")

    @unittest.skipUnless(os.name == "nt", "RegisterHotKey needs Windows")
    def test_listener_still_polls_when_chord_is_invalid(self):
        from denn_computer_use import control
        polls = []
        listener = hotkey.HotkeyListener(
            lambda: None, spec="bogus chord",
            on_poll=lambda: polls.append(1), poll_interval=0.03)
        listener.start()
        try:
            deadline = time.time() + 2.0
            while not polls and time.time() < deadline:
                time.sleep(0.02)
        finally:
            listener.stop()
            hotkey._ACTIVE.update(spec="", registered=False, note="")
            control.set_hotkey_label("")
        self.assertFalse(listener.registered)
        self.assertTrue(listener.error)
        self.assertTrue(polls)


if __name__ == "__main__":
    unittest.main()