# -*- coding: utf-8 -*-
"""End-to-end smoke test for the denn-computer-use stdio MCP server.

Spawns ``python -m denn_computer_use mcp`` over stdio and exercises the
protocol end to end on a real Windows desktop:

  1. initialize / tools/list; verifies all eight tools are exposed;
  2. pause -> read-only snapshot still works, act is refused with
     PAUSED_BY_USER -> resume restores normal operation;
  3. drives the Win32 component sandbox (edit / buttons / checkbox / radio /
     list / combobox / keyboard typing);
  4. drives Windows Calculator (7 + 8 = 15);
  5. session_resume rebinds the current window and returns a fresh snapshot;
  6. capture: screenshot produces a real PNG, start/stop toggles the yellow
     recording frame;
  7. HUD lifecycle: visible right after activity, auto-hidden after 4s idle;
  8. --hold N keeps the connection open for N seconds for external screenshots.

Usage:
    python -X utf8 tools/mcp_e2e.py --hold 4
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SANDBOX = os.path.join(HERE, "uia_sandbox.py")
STATUS_FILE = os.path.join(ROOT, "var", "mcp_sandbox_status.json")

NODE_RE = re.compile(r'\[(e\d+)\]\s+(\S+)(?:\s+"([^"]*)")?')

# Windows Calculator uses localized UIA names; keep English + zh-CN label sets
# so the smoke test runs on both English and Chinese Windows installs.
CALC_APP_NAMES = ("Calculator", "\u8ba1\u7b97\u5668")
CALC_DISPLAY_RE = re.compile("(?:Display is|\u663e\u793a\u4e3a)\\s*15\\b")


def log(tag, text):
    print("[%s] %s" % (tag, text), flush=True)


def one_line(text, limit=180):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def find_node(snapshot, role, name=None):
    """Find a node by role/name in snapshot text; returns (ref, full line)."""
    for line in snapshot.splitlines():
        m = NODE_RE.search(line)
        if not m or m.group(2) != role:
            continue
        if name is None or (m.group(3) or "") == name:
            return m.group(1), line.strip()
    raise AssertionError("node not found: role=%s name=%r\n%s" % (role, name, snapshot))


def has_node(snapshot, role, name):
    for line in snapshot.splitlines():
        m = NODE_RE.search(line)
        if m and m.group(2) == role and (m.group(3) or "") == name:
            return True
    return False


def find_any(snapshot, role, names):
    for name in names:
        if has_node(snapshot, role, name):
            return find_node(snapshot, role, name)
    raise AssertionError("none of %r found for role=%s" % (names, role))


class StdioMcpClient(object):
    """Minimal newline-delimited JSON-RPC client for the bundled MCP server."""

    def __init__(self, backend="uia", extra_env=None):
        env = os.environ.copy()
        env.update(extra_env or {})
        cmd = [sys.executable, "-X", "utf8", "-m", "denn_computer_use", "mcp",
               "--backend", backend]
        self.proc = subprocess.Popen(
            cmd, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            bufsize=1)
        self._id = 0
        self._stderr = []
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        self._rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}})
        self._notify("notifications/initialized")

    def _drain_stderr(self):
        try:
            for line in self.proc.stderr:
                self._stderr.append(line.rstrip())
                if len(self._stderr) > 200:
                    del self._stderr[:100]
        except Exception:
            pass

    def _send(self, payload):
        data = json.dumps(payload, ensure_ascii=False)
        self.proc.stdin.write(data + "\n")
        self.proc.stdin.flush()

    def _notify(self, method, params=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

    def _rpc(self, method, params=None):
        self._id += 1
        request_id = self._id
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("MCP server exited unexpectedly; stderr: %s"
                                   % " | ".join(self._stderr[-10:]))
            try:
                response = json.loads(line)
            except ValueError:
                continue
            if response.get("id") != request_id:
                continue
            if "error" in response:
                raise RuntimeError("MCP error for %s: %s" % (method, response["error"]))
            return response.get("result") or {}

    def tools(self):
        result = self._rpc("tools/list")
        return result.get("tools") or []

    def schemas(self):
        return [{"function": {"name": t["name"], "parameters": t.get("inputSchema") or {}}}
                for t in self.tools()]

    def call(self, tool, args=None):
        result = self._rpc("tools/call", {"name": tool, "arguments": args or {}})
        parts = []
        for item in result.get("content") or []:
            if item.get("type") == "text":
                parts.append(item.get("text") or "")
        return {"ok": not bool(result.get("isError")), "content": "\n".join(parts)}

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class Driver(object):
    def __init__(self, client):
        self.client = client
        self.snapshots = 0
        self.acts = 0
        self.snap_ms = []
        self.act_ms = []

    def call(self, tool, args=None):
        res = self.client.call(tool, args or {})
        text = res.get("content") or ""
        if not res.get("ok"):
            raise AssertionError("MCP tool %s failed: %s" % (tool, one_line(text, 400)))
        return text

    def snap(self, app=None, **kw):
        t = time.perf_counter()
        args = {}
        if app is not None:
            args["app"] = app
        args.update(kw)
        text = self.call("snapshot", args)
        self.snap_ms.append((time.perf_counter() - t) * 1000)
        self.snapshots += 1
        return text

    def act(self, kind, ref=None, **kw):
        t = time.perf_counter()
        args = {"kind": kind}
        if ref is not None:
            args["ref"] = ref
        args.update(kw)
        text = self.call("act", args)
        self.act_ms.append((time.perf_counter() - t) * 1000)
        self.acts += 1
        return text


def start_sandbox():
    os.makedirs(os.path.dirname(STATUS_FILE), exist_ok=True)
    if os.path.exists(STATUS_FILE):
        os.remove(STATUS_FILE)
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", SANDBOX, "--auto-close", "180",
         "--status-file", STATUS_FILE],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace")
    ready = threading.Event()
    seen = []

    def watch():
        for line in proc.stdout:
            seen.append(line.strip())
            if line.startswith("ready"):
                ready.set()

    threading.Thread(target=watch, daemon=True).start()
    if not ready.wait(10):
        raise RuntimeError("sandbox window failed to start: %s" % " | ".join(seen))
    return proc


def window_id_for(d, app, pid=None):
    """Return the first window id listed for app (optionally filtered by pid)."""
    listing = d.call("list_windows", {"app": app})
    for line in listing.splitlines():
        m = re.search(r"(w:[0-9a-f]+).*?pid=(\d+)", line)
        if not m:
            continue
        if pid is None or int(m.group(2)) == int(pid):
            return m.group(1)
    raise AssertionError("no window found for app=%r pid=%r: %s" % (app, pid, one_line(listing)))


def exercise_sandbox(d, window_id):
    snap = d.snap(window_id=window_id, max_nodes=120)
    log("sandbox.snapshot", "\n" + snap)

    # 1) Edit box: ValuePattern write
    edit, _ = find_node(snap, "edit")
    out = d.act("set_value", edit, text="hello from MCP")
    log("act.set_value", one_line(out))
    snap = d.snap(window_id=window_id, max_nodes=120)
    assert "hello from MCP" in snap
    log("check", "edit value written")

    # 2) Button click (InvokePattern) -> status label + list item both update
    save, _ = find_node(snap, "button", "Save")
    out = d.act("click", save)
    log("act.click(Save)", one_line(out))
    snap = d.snap(window_id=window_id, max_nodes=120)
    assert "Status: Saved hello from MCP" in snap, snap
    find_node(snap, "listitem", "Saved: hello from MCP")
    log("check", "status label and list item updated to Saved")

    # 3) Checkbox TogglePattern
    notify, _ = find_node(snap, "checkbox", "Enable notifications")
    log("act.check", one_line(d.act("check", notify)))
    snap = d.snap(window_id=window_id, max_nodes=120)
    assert "Status: Notifications enabled" in snap, snap
    log("check", "checkbox checked and status shows Notifications enabled")

    # 4) Radio button SelectionItemPattern
    mode_b, _ = find_node(snap, "radiobutton", "Mode B")
    log("act.click(Mode B)", one_line(d.act("click", mode_b)))
    snap = d.snap(window_id=window_id, max_nodes=120)
    _, line = find_node(snap, "radiobutton", "Mode B")
    assert "selected" in line, line
    log("check", "radio Mode B selected")

    # 5) List box SelectionItemPattern
    item_b, _ = find_node(snap, "listitem", "Item B")
    log("act.select(Item B)", one_line(d.act("select", item_b)))
    snap = d.snap(window_id=window_id, max_nodes=120)
    _, line = find_node(snap, "listitem", "Item B")
    assert "selected" in line, line
    log("check", "list item Item B selected")

    # 6) ComboBox: expand -> select High -> ValuePattern write Medium
    combo, _ = find_node(snap, "combobox", "Priority")
    log("act.expand(Priority)", one_line(d.act("expand", combo)))
    snap = d.snap(window_id=window_id, max_nodes=120)
    high, _ = find_node(snap, "listitem", "High")
    log("act.select(High)", one_line(d.act("select", high)))
    snap = d.snap(window_id=window_id, max_nodes=120)
    _, line = find_node(snap, "combobox", "Priority")
    assert 'value="High"' in line, line
    log("check", "combobox value=High")
    combo, _ = find_node(snap, "combobox", "Priority")
    log("act.set_value(Priority,Medium)", one_line(d.act("set_value", combo, text="Medium")))
    snap = d.snap(window_id=window_id, max_nodes=120)
    _, line = find_node(snap, "combobox", "Priority")
    assert 'value="Medium"' in line, line
    log("check", "combobox ValuePattern value=Medium")

    # 7) Keyboard path (SendInput): Clear then type
    clear, _ = find_node(snap, "button", "Clear")
    d.act("click", clear)
    snap = d.snap(window_id=window_id, max_nodes=120)
    edit, _ = find_node(snap, "edit")
    log("act.type", one_line(d.act("type", edit, text="typed via MCP")))
    snap = d.snap(window_id=window_id, max_nodes=120)
    _, line = find_node(snap, "edit")
    assert "typed via MCP" in line, line
    log("check", "keyboard typed via MCP succeeded")

    # 8) Stale ref protection: advance the snapshot, then use the old sid's ref
    old_sid = re.search(r"snapshot (s\w+)", snap).group(1)
    d.act("focus", edit)
    res = d.client.call("act", {"kind": "click", "ref": "@%s:%s" % (old_sid, edit)})
    assert not res.get("ok"), res
    assert "REF_OUT_OF_SNAPSHOT" in (res.get("content") or ""), res
    log("check", "stale ref rejected: " + one_line(res.get("content")))


def _launch_calculator(d):
    subprocess.Popen(["calc.exe"])
    app = "Calculator"
    deadline = time.time() + 15
    listing = ""
    while time.time() < deadline:
        for candidate in CALC_APP_NAMES:
            listing = d.call("list_windows", {"app": candidate})
            if re.search(r"w:[0-9a-f]+", listing):
                app = candidate
                break
        else:
            time.sleep(0.5)
            continue
        break
    else:
        raise AssertionError("calculator window did not appear")
    log("list_windows(Calculator)", one_line(listing))
    return app, window_id_for(d, app)


def exercise_calculator(d):
    app, window_id = _launch_calculator(d)
    seven_names = ("Seven", "\u4e03")
    equals_names = ("Equals", "\u7b49\u4e8e")
    plus_names = ("Plus", "\u52a0")
    eight_names = ("Eight", "\u516b")

    # UWP apps grow their control tree after launch: wait for the keys.
    deadline = time.time() + 12
    snap = ""
    while time.time() < deadline:
        snap = d.snap(window_id=window_id, max_nodes=200)
        if all(any(has_node(snap, "button", n) for n in names)
               for names in (seven_names, equals_names)):
            break
        time.sleep(0.4)
    else:
        raise AssertionError("calculator control tree not ready: %s" % one_line(snap, 240))
    log("calc.snapshot", "first line: " + snap.splitlines()[0] + " / %d node lines" % len(snap.splitlines()))
    clear, _ = find_any(snap, "button", ("Clear", "\u6e05\u9664"))
    log("act.clear", one_line(d.act("click", clear)))
    snap = d.snap(window_id=window_id, max_nodes=200)
    seven, _ = find_any(snap, "button", seven_names)
    plus, _ = find_any(snap, "button", plus_names)
    eight, _ = find_any(snap, "button", eight_names)
    equals, _ = find_any(snap, "button", equals_names)
    for ref in (seven, plus, eight, equals):
        log("act.click", one_line(d.act("click", ref)))
    snap = d.snap(window_id=window_id, max_nodes=200)
    assert CALC_DISPLAY_RE.search(snap), snap
    log("check", "calculator 7 + 8 = 15 succeeded (four clicks reusing the same snapshot refs)")


def visible_windows_of_pid(pid):
    """All visible top-level windows owned by pid (HUD is a tool window with no title)."""
    import ctypes
    import ctypes.wintypes as wt
    user32 = ctypes.windll.user32
    rows = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _callback(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            owner = wt.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if int(owner.value) == int(pid):
                rect = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                rows.append((int(hwnd), rect.right - rect.left, rect.bottom - rect.top))
        return True

    user32.EnumWindows(_callback, 0)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hold", type=float, default=0.0)
    parser.add_argument("--backend", default="uia")
    args = parser.parse_args()

    # The consent dialog would wait 10s for a human click; let the smoke test
    # auto-allow so it can drive type/keyboard actions unattended.
    os.environ["DENN_CONSENT"] = "0"

    sandbox = None
    client = None
    try:
        sandbox = start_sandbox()
        client = StdioMcpClient(backend=args.backend, extra_env={"DENN_CONSENT": "0"})
        log("mcp.pid", str(client.proc.pid))
        schemas = client.schemas()
        names = [s["function"]["name"] for s in schemas]
        log("mcp.schemas", ", ".join(names))
        for s in schemas:
            f = s["function"]
            log("schema", "%s(%s)" % (f["name"], ", ".join(sorted((f.get("parameters") or {}).get("properties", {})))))
        assert names == ["status", "list_windows", "snapshot", "act", "pause", "resume", "capture", "session_resume"], names

        d = Driver(client)
        log("tool.status", one_line(d.call("status")))
        listing = d.call("list_windows", {"app": "Denn Sandbox"})
        log("tool.list_windows(Denn Sandbox)", one_line(listing))
        sandbox_wid = window_id_for(d, "Denn Sandbox", pid=sandbox.pid)

        # pause / resume: shared pause flag -- read-only snapshot works while
        # paused, act is refused with PAUSED_BY_USER, resume restores operation.
        log("tool.pause", one_line(d.call("pause", {"reason": "e2e", "seconds": 120})))
        paused_status = d.call("status")
        assert "control: paused" in paused_status, paused_status
        snap_while_paused = d.call("snapshot", {"window_id": sandbox_wid, "max_nodes": 60})
        edit_ref, _ = find_node(snap_while_paused, "edit")
        blocked = client.call("act", {"kind": "set_value", "ref": edit_ref, "text": "should be blocked"})
        assert not blocked.get("ok") and "PAUSED_BY_USER" in (blocked.get("content") or ""), blocked
        log("pause.act_blocked", one_line(blocked.get("content")))
        log("pause.wait_allowed", one_line(d.call("act", {"kind": "wait", "ms": 1}).splitlines()[0]))
        log("tool.resume", one_line(d.call("resume", {})))
        assert "control: active" in d.call("status")
        log("check", "pause -> act refused PAUSED_BY_USER -> resume round-trip OK")

        exercise_sandbox(d, sandbox_wid)
        exercise_calculator(d)

        # session_resume: restore the most recently saved session in this
        # MCP process (should rebind to the current calculator window).
        t = time.perf_counter()
        resumed = d.call("session_resume", {})
        log("tool.session_resume", "%.0fms | %s" % ((time.perf_counter() - t) * 1000, one_line(resumed.splitlines()[0], 140)))
        assert resumed.startswith("resumed session "), resumed
        assert any(name in resumed for name in CALC_APP_NAMES) and "[e" in resumed, resumed.splitlines()[-3:]

        # capture: full-screen PNG + recording yellow-frame toggle
        cap_dir = os.path.join(ROOT, "var", "e2e_capture")
        os.makedirs(cap_dir, exist_ok=True)
        shot_path = os.path.join(cap_dir, "e2e_shot.png")
        if os.path.exists(shot_path):
            os.remove(shot_path)
        log("capture.start", one_line(d.call("capture", {"action": "start"})))
        log("capture.stop", one_line(d.call("capture", {"action": "stop"})))
        t = time.perf_counter()
        res = d.call("capture", {"action": "screenshot", "path": shot_path})
        log("capture.screenshot", "%.0fms | %s" % ((time.perf_counter() - t) * 1000, one_line(res)))
        assert os.path.exists(shot_path), shot_path
        with open(shot_path, "rb") as fh:
            head = fh.read(24)
        assert head[:8] == b"\x89PNG\r\n\x1a\n", head
        w, h = struct.unpack(">II", head[16:24])
        assert w >= 800 and h >= 600, (w, h)
        log("check", "capture screenshot PNG written: %dx%d %d bytes" % (w, h, os.path.getsize(shot_path)))

        avg = lambda xs: sum(xs) / len(xs) if xs else 0.0
        log("timing", "snapshot x%d avg %.0fms / act x%d avg %.0fms (includes stdio pipe round-trip)" % (
            d.snapshots, avg(d.snap_ms), d.acts, avg(d.act_ms)))

        # HUD lifecycle: visible right after activity, auto-hidden after idle lingering.
        if os.name == "nt":
            now_wins = visible_windows_of_pid(client.proc.pid)
            log("hud.visible_now", "pid=%s visible top-level windows: %d %s" % (client.proc.pid, len(now_wins), now_wins))
            assert now_wins, "HUD should still be briefly visible after the last operation"
            time.sleep(4.0)
            idle_wins = visible_windows_of_pid(client.proc.pid)
            log("hud.after_idle", "visible top-level windows after 4s idle: %d %s" % (len(idle_wins), idle_wins))
            assert not idle_wins, "HUD should auto-hide after the result: %s" % idle_wins
        if args.hold > 0:
            log("hold", "keeping connection open for %.1fs for screenshots (HUD should be top-right)" % args.hold)
            time.sleep(args.hold)
        log("result", "E2E OK")
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if sandbox is not None and sandbox.poll() is None:
            sandbox.terminate()


if __name__ == "__main__":
    main()