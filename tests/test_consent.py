import os
import shutil
import tempfile
import unittest
from unittest import mock

from denn_computer_use import consent
from denn_computer_use.backends.fake import FakeBackend
from denn_computer_use.consent import ConsentRequest, DialogConsent
from denn_computer_use.hud import RecordingHud
from denn_computer_use.session import Session


class FakeProvider(object):
    """Stand-in for DialogConsent: scripted answers, records every request."""

    enabled = True

    def __init__(self, answers, countdown_s=10.0, idle_s=10.0):
        self.answers = list(answers)
        self.countdown_s = countdown_s
        self.idle_s = idle_s
        self.requests = []

    def ask(self, request):
        self.requests.append(request)
        return self.answers.pop(0) if self.answers else "allow"


class GuardedBackend(FakeBackend):
    """FakeBackend that calls the session's guard before set_value (keyboard fallback path)."""

    def act(self, action, target, snapshot, *, guard=None, **kwargs):
        if action.kind == "set_value" and guard is not None:
            guard("keyboard fallback")
        return FakeBackend.act(self, action, target, snapshot)


class ConsentGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="denn-consent-")
        self._old_state = os.environ.get("DENN_STATE_DIR")
        os.environ["DENN_STATE_DIR"] = self._tmp
        self.tick = [1000]
        self.idle = [60.0]
        self._patches = [
            mock.patch("denn_computer_use.consent.last_input_tick", side_effect=lambda: self.tick[0]),
            mock.patch("denn_computer_use.consent.idle_seconds", side_effect=lambda: self.idle[0]),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        if self._old_state is None:
            os.environ.pop("DENN_STATE_DIR", None)
        else:
            os.environ["DENN_STATE_DIR"] = self._old_state
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _session(self, provider=None, backend=None):
        hud = RecordingHud()
        session = Session(backend or FakeBackend(), hud=hud,
                          consent=provider, settle=0.0)
        session.snapshot(app="Demo Notes")
        return session, hud

    # -- which actions ask -------------------------------------------------
    def test_semantic_actions_never_ask(self):
        provider = FakeProvider(["deny"])
        session, _ = self._session(provider)
        result = session.act({"kind": "click", "ref": "e3"})
        self.assertTrue(result.ok, result.error)
        result = session.act({"kind": "set_value", "ref": "e2", "text": "hi"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(provider.requests, [])

    def test_type_asks_then_denied(self):
        provider = FakeProvider(["deny"])
        session, _ = self._session(provider)
        result = session.act({"kind": "type", "ref": "e2", "text": "hello"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code.value, "CONTROL_DENIED")
        self.assertEqual(len(provider.requests), 1)
        request = provider.requests[0]
        self.assertEqual(request.kind, "type")
        self.assertIn("type e2", request.summary)
        self.assertIn("hello", request.summary)
        self.assertIn("Demo Notes", request.window)
        self.assertEqual(request.countdown_s, 10.0)

    def test_allow_grants_control_period_no_repeat_ask(self):
        provider = FakeProvider(["allow", "deny"])
        session, _ = self._session(provider)
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "a"}).ok)
        self.assertTrue(session.consent_granted)
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "b"}).ok)
        self.assertEqual(len(provider.requests), 1)

    def test_timeout_allow_grants_without_click(self):
        provider = FakeProvider(["timeout_allow"])
        session, _ = self._session(provider)
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "x"}).ok)
        self.assertEqual(len(provider.requests), 1)

    def test_pointer_click_and_key_are_invasive(self):
        cases = (
            ("press", {"keys": ["ctrl", "s"]}),
            ("key", {"key": "enter"}),
            ("pointer_click", None),
        )
        for kind, args in cases:
            provider = FakeProvider(["deny"])
            session, _ = self._session(provider)
            action = {"kind": kind, "ref": "e2"}
            if kind == "pointer_click":
                action = {"kind": kind, "x": 10, "y": 10}
            elif args:
                action.update(args)
            result = session.act(action)
            # the fake backend does not implement these, but the gate runs first
            self.assertFalse(result.ok)
            self.assertEqual(result.error.code.value, "CONTROL_DENIED", (kind, result.error))
            self.assertEqual(len(provider.requests), 1, kind)

    # -- control period lifetime --------------------------------------------
    def test_human_input_after_grant_revokes_consent(self):
        provider = FakeProvider(["allow", "deny"])
        session, _ = self._session(provider)
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "a"}).ok)
        self.tick[0] = 1500  # the person touched the mouse/keyboard
        result = session.act({"kind": "type", "ref": "e2", "text": "b"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code.value, "CONTROL_DENIED")
        self.assertEqual(len(provider.requests), 2)
        self.assertFalse(session.consent_granted)

    def test_allow_grace_window_absorbs_the_click(self):
        provider = FakeProvider(["allow", "deny"])
        session, _ = self._session(provider)
        # Consent is clicked (allow) -> floor = tick + 1s grace.  The fake backend
        # refuses `press` without sending input, so the floor stays at 2000.
        result = session.act({"kind": "press", "ref": "e2", "keys": ["ctrl", "s"]})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code.value, "NOT_SUPPORTED")
        self.assertTrue(session.consent_granted)
        self.tick[0] = 1800  # inside the 1s grace after clicking Allow
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "a"}).ok)
        self.assertEqual(len(provider.requests), 1)  # no second dialog
        self.tick[0] = 2600  # later than our own input -> the human took the desktop back
        result = session.act({"kind": "type", "ref": "e2", "text": "b"})
        self.assertEqual(result.error.code.value, "CONTROL_DENIED")
        self.assertEqual(len(provider.requests), 2)

    # -- denial cooldown ------------------------------------------------------
    def test_deny_cooldown_user_control_until_idle(self):
        provider = FakeProvider(["deny", "allow"], idle_s=10.0)
        session, _ = self._session(provider)
        result = session.act({"kind": "type", "ref": "e2", "text": "a"})
        self.assertEqual(result.error.code.value, "CONTROL_DENIED")
        self.idle[0] = 1.0  # the person is still active
        result = session.act({"kind": "type", "ref": "e2", "text": "a"})
        self.assertEqual(result.error.code.value, "USER_CONTROL")
        self.assertEqual(len(provider.requests), 1)  # no dialog while the person is busy
        self.idle[0] = 12.0  # idle long enough -> ask again
        result = session.act({"kind": "type", "ref": "e2", "text": "a"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(len(provider.requests), 2)

    def test_user_busy_during_countdown_counts_as_denied(self):
        provider = FakeProvider(["user_busy", "allow"], idle_s=10.0)
        session, _ = self._session(provider)
        result = session.act({"kind": "type", "ref": "e2", "text": "a"})
        self.assertEqual(result.error.code.value, "USER_CONTROL")
        self.idle[0] = 2.0
        result = session.act({"kind": "type", "ref": "e2", "text": "a"})
        self.assertEqual(result.error.code.value, "USER_CONTROL")
        self.assertEqual(len(provider.requests), 1)
        self.idle[0] = 30.0
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "a"}).ok)

    def test_prompt_failure_fails_closed(self):
        class BoomProvider(FakeProvider):
            def ask(self, request):
                self.requests.append(request)
                raise RuntimeError("no tk")

        provider = BoomProvider([])
        session, _ = self._session(provider)
        result = session.act({"kind": "type", "ref": "e2", "text": "a"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code.value, "CONTROL_UNAVAILABLE")

    def test_error_answer_maps_to_control_unavailable(self):
        provider = FakeProvider(["error"])
        session, _ = self._session(provider)
        result = session.act({"kind": "type", "ref": "e2", "text": "a"})
        self.assertEqual(result.error.code.value, "CONTROL_UNAVAILABLE")

    # -- keyboard fallback of set_value ---------------------------------------
    def test_set_value_keyboard_fallback_is_guarded(self):
        provider = FakeProvider(["deny"])
        session, _ = self._session(provider, backend=GuardedBackend())
        result = session.act({"kind": "set_value", "ref": "e2", "text": "hi"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code.value, "CONTROL_DENIED")
        self.assertEqual(len(provider.requests), 1)
        self.assertEqual(provider.requests[0].kind, "keyboard")
        self.assertIn("keyboard fallback", provider.requests[0].summary)

    def test_set_value_keyboard_fallback_allowed(self):
        provider = FakeProvider(["allow"])
        session, _ = self._session(provider, backend=GuardedBackend())
        result = session.act({"kind": "set_value", "ref": "e2", "text": "hi"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(len(provider.requests), 1)

    # -- pause integration -----------------------------------------------------
    def test_pause_blocks_writes_and_wait_still_works(self):
        provider = FakeProvider(["allow"])
        session, hud = self._session(provider)
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "a"}).ok)
        self.assertTrue(session.consent_granted)

        session.set_paused(True, reason="meeting", by="user:cli")
        self.assertFalse(session.consent_granted)
        for action in ({"kind": "click", "ref": "e3"},
                       {"kind": "set_value", "ref": "e2", "text": "b"},
                       {"kind": "type", "ref": "e2", "text": "c"}):
            result = session.act(action)
            self.assertFalse(result.ok, action)
            self.assertEqual(result.error.code.value, "PAUSED_BY_USER", action)
            self.assertEqual(result.error.details["reason"], "meeting")
        self.assertEqual(len(provider.requests), 1)  # paused refuses before asking
        self.assertTrue(session.act({"kind": "wait", "ms": 1}).ok)
        session.snapshot(app="Demo Notes")  # read-only still fine

        # HUD stayed on the pause banner
        self.assertTrue(hud.paused)
        self.assertIn(("paused", True, "⏸ Desktop control paused · press Ctrl+Alt+P to resume (meeting)"), hud.effects)

        session.set_paused(False, by="user:cli")
        self.assertFalse(hud.paused)
        self.assertTrue(session.act({"kind": "click", "ref": "e3"}).ok)
        # consent was revoked by the pause -> the next type asks again
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "d"}).ok)
        self.assertEqual(len(provider.requests), 2)

    def test_pause_flag_written_by_another_process_is_seen(self):
        from denn_computer_use import control
        provider = FakeProvider(["allow"])
        session, hud = self._session(provider)
        control.set_paused(True, by="user:hotkey")
        result = session.act({"kind": "click", "ref": "e3"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code.value, "PAUSED_BY_USER")
        self.assertEqual(result.error.details["by"], "user:hotkey")
        self.assertTrue(hud.paused)
        control.set_paused(False, by="user:hotkey")

    def test_default_session_never_asks(self):
        session = Session(FakeBackend(), settle=0.0)
        session.snapshot(app="Demo Notes")
        result = session.act({"kind": "type", "ref": "e2", "text": "x"})
        self.assertTrue(result.ok, result.error)
        self.assertFalse(session.consent_granted)

    def test_zero_countdown_disables_prompt(self):
        provider = FakeProvider(["deny"], countdown_s=0.0)
        session, _ = self._session(provider)
        self.assertTrue(session.act({"kind": "type", "ref": "e2", "text": "x"}).ok)
        self.assertEqual(provider.requests, [])


class DialogConsentTests(unittest.TestCase):
    def test_timeout_without_input_auto_allows(self):
        asked = []
        provider = DialogConsent(countdown_s=10, ask_fn=lambda req, sec: asked.append(sec) or "timeout",
                                 input_tick=lambda: 500)
        answer = provider.ask(ConsentRequest(kind="type", summary="type e2 'x'"))
        self.assertEqual(answer, "timeout_allow")
        self.assertEqual(asked, [10.0])

    def test_timeout_with_input_during_countdown_is_user_busy(self):
        ticks = iter([100, 250])
        provider = DialogConsent(countdown_s=10, ask_fn=lambda req, sec: "timeout",
                                 input_tick=lambda: next(ticks))
        answer = provider.ask(ConsentRequest(kind="type", summary="x"))
        self.assertEqual(answer, "user_busy")

    def test_allow_and_deny_pass_through(self):
        for raw in ("allow", "deny", "error", "weird"):
            provider = DialogConsent(countdown_s=10, ask_fn=lambda req, sec, raw=raw: raw,
                                     input_tick=lambda: 0)
            expected = raw if raw in ("allow", "deny") else "error"
            self.assertEqual(provider.ask(ConsentRequest(kind="key", summary="x")), expected)

    def test_zero_countdown_skips_dialog(self):
        def boom(req, sec):
            raise AssertionError("dialog must not be shown")

        provider = DialogConsent(countdown_s=0, ask_fn=boom)
        self.assertEqual(provider.ask(ConsentRequest(kind="type", summary="x")), "timeout_allow")

    def test_exit_code_mapping(self):
        self.assertEqual(consent.answer_from_exit_code(10), "allow")
        self.assertEqual(consent.answer_from_exit_code(11), "deny")
        self.assertEqual(consent.answer_from_exit_code(12), "timeout")
        self.assertEqual(consent.answer_from_exit_code(1), "error")
        self.assertEqual(consent.answer_from_exit_code(None), "error")

    def test_tick_after_handles_wrap_and_future_floor(self):
        self.assertTrue(consent.tick_after(1500, 1000))
        self.assertFalse(consent.tick_after(1000, 1000))
        self.assertFalse(consent.tick_after(1800, 2000))  # grace floor in the future
        self.assertTrue(consent.tick_after(5, 0xFFFFFFF0))  # wrapped past 0
        self.assertFalse(consent.tick_after(0xFFFFFFF0, 5))
        self.assertFalse(consent.tick_after(0, 1000))

    def test_invasive_kinds(self):
        self.assertEqual(consent.INVASIVE_KINDS,
                         frozenset(("type", "press", "key", "pointer_click")))


if __name__ == "__main__":
    unittest.main()