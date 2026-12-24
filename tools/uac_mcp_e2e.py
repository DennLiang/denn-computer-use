# -*- coding: utf-8 -*-
"""通过 UAC 自己的 MCP 桥（core.mcp_bridge）端到端调用 denn-computer-use 工具。

用法（工作目录任意，用 Python39）：
    python -X utf8 tools/uac_mcp_e2e.py --hold 4

流程：
  1. 用 UAC 配置（~/.uac/mcp.json）里的 denn-computer-use 条目建 ScopedMcpManager；
  2. status / list_windows / snapshot / act / pause / resume / capture / session_resume 八个 MCP 工具全部经 mgr.call("mcp__denn-computer-use__*") 调用；
      （开工前设 DENN_CONSENT=0，避免 type/键盘动作弹接管确认窗）
  2b. pause → 只读 snapshot 仍可用、act 被拒 PAUSED_BY_USER → resume 恢复；
  3. 先操纵 Win32 组件靶场（输入框/按钮/复选框/单选框/列表/下拉框/键盘输入），
     再操纵 Windows 计算器（7 + 8 = 15）；
  4. 校验 capture 工具：screenshot 生成真实 PNG、start/stop 黄框开关；
  5. 校验 HUD 生命周期：操作后 MCP 进程有可见顶层小窗，空闲 4s 后自动隐藏为 0 个；
  6. --hold 秒数内保持 MCP 连接，方便外部截图取证。
"""
import argparse
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UAC_ROOT = r"D:\ai projects\universal_ai_console"
if UAC_ROOT not in sys.path:
    sys.path.insert(0, UAC_ROOT)
from core import mcp_bridge  # noqa: E402

SERVER = "denn-computer-use"
PREFIX = "mcp__%s__" % SERVER
SANDBOX = os.path.join(HERE, "uia_sandbox.py")
STATUS_FILE = os.path.join(ROOT, "var", "uac_mcp_sandbox_status.json")

NODE_RE = re.compile(r'\[(e\d+)\]\s+(\S+)(?:\s+"([^"]*)")?')


def log(tag, text):
    print("[%s] %s" % (tag, text), flush=True)


def one_line(text, limit=180):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def find_node(snapshot, role, name=None):
    """在 snapshot 文本里按 role/name 找节点，返回 (ref, 整行)。"""
    for line in snapshot.splitlines():
        m = NODE_RE.search(line)
        if not m or m.group(2) != role:
            continue
        if name is None or (m.group(3) or "") == name:
            return m.group(1), line.strip()
    raise AssertionError("节点不存在：role=%s name=%r\n%s" % (role, name, snapshot))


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
        raise RuntimeError("靶场窗口启动失败：%s" % " | ".join(seen))
    return proc


class Driver(object):
    def __init__(self, mgr):
        self.mgr = mgr
        self.snapshots = 0
        self.acts = 0
        self.snap_ms = []
        self.act_ms = []

    def call(self, tool, args=None):
        res = self.mgr.call(PREFIX + tool, args or {})
        text = res.get("content") or ""
        if not res.get("ok"):
            raise AssertionError("MCP 工具 %s 失败：%s" % (tool, one_line(text, 400)))
        return text

    def snap(self, app, **kw):
        t = time.perf_counter()
        args = {"app": app}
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


def exercise_sandbox(d):
    app = "靶场"
    snap = d.snap(app, max_nodes=120)
    log("sandbox.snapshot", "\n" + snap)

    # 1) 输入框：ValuePattern 写入
    edit, _ = find_node(snap, "edit")
    out = d.act("set_value", edit, text="hello from UAC MCP")
    log("act.set_value", one_line(out))
    snap = d.snap(app, max_nodes=120)
    assert "hello from UAC MCP" in snap
    log("check", "输入框值已写入")

    # 2) 按钮点击（InvokePattern）→ 状态标签 + 列表项同时变化
    save, _ = find_node(snap, "button", "保存")
    out = d.act("click", save)
    log("act.click(保存)", one_line(out))
    snap = d.snap(app, max_nodes=120)
    assert "状态：已保存 hello from UAC MCP" in snap, snap
    find_node(snap, "listitem", "已保存：hello from UAC MCP")
    log("check", "状态标签与列表项均更新为已保存")

    # 3) 复选框 TogglePattern
    notify, _ = find_node(snap, "checkbox", "启用通知")
    log("act.check", one_line(d.act("check", notify)))
    snap = d.snap(app, max_nodes=120)
    assert "状态：通知已启用" in snap, snap
    log("check", "复选框已勾选且状态变为通知已启用")

    # 4) 单选框 SelectionItemPattern
    mode_b, _ = find_node(snap, "radiobutton", "模式 B")
    log("act.click(模式 B)", one_line(d.act("click", mode_b)))
    snap = d.snap(app, max_nodes=120)
    _, line = find_node(snap, "radiobutton", "模式 B")
    assert "selected" in line, line
    log("check", "单选 模式 B 已选中")

    # 5) 列表框 SelectionItemPattern
    item_b, _ = find_node(snap, "listitem", "条目 B")
    log("act.select(条目 B)", one_line(d.act("select", item_b)))
    snap = d.snap(app, max_nodes=120)
    _, line = find_node(snap, "listitem", "条目 B")
    assert "selected" in line, line
    log("check", "列表项 条目 B 已选中")

    # 6) 下拉框：展开 → 选「高」→ 再 ValuePattern 写「中」
    combo, _ = find_node(snap, "combobox", "优先级")
    log("act.expand(优先级)", one_line(d.act("expand", combo)))
    snap = d.snap(app, max_nodes=120)
    high, _ = find_node(snap, "listitem", "高")
    log("act.select(高)", one_line(d.act("select", high)))
    snap = d.snap(app, max_nodes=120)
    _, line = find_node(snap, "combobox", "优先级")
    assert 'value="高"' in line, line
    log("check", "下拉框 value=高")
    combo, _ = find_node(snap, "combobox", "优先级")
    log("act.set_value(优先级,中)", one_line(d.act("set_value", combo, text="中")))
    snap = d.snap(app, max_nodes=120)
    _, line = find_node(snap, "combobox", "优先级")
    assert 'value="中"' in line, line
    log("check", "下拉框 ValuePattern value=中")

    # 7) 键盘输入路径（SendInput）：清空后用 type 写入
    clear, _ = find_node(snap, "button", "清空")
    d.act("click", clear)
    snap = d.snap(app, max_nodes=120)
    edit, _ = find_node(snap, "edit")
    log("act.type", one_line(d.act("type", edit, text="typed via UAC")))
    snap = d.snap(app, max_nodes=120)
    _, line = find_node(snap, "edit")
    assert "typed via UAC" in line, line
    log("check", "键盘输入 typed via UAC 成功")

    # 8) 过期 ref 保护：先把快照推进一代，再用上一代 snapshot id 的 ref
    old_sid = re.search(r"snapshot (s\w+)", snap).group(1)
    d.act("focus", edit)
    res = d.mgr.call(PREFIX + "act", {"kind": "click", "ref": "@%s:%s" % (old_sid, edit)})
    assert not res.get("ok"), res
    assert "REF_OUT_OF_SNAPSHOT" in (res.get("content") or ""), res
    log("check", "过期 ref 被拒：" + one_line(res.get("content")))


def exercise_calculator(d):
    app = "计算器"
    subprocess.Popen(["calc.exe"])
    deadline = time.time() + 15
    while time.time() < deadline:
        listing = d.call("list_windows", {"app": app})
        if re.search(r"w:[0-9a-f]+", listing):
            break
        time.sleep(0.5)
    else:
        raise AssertionError("计算器窗口未出现")
    log("list_windows(计算器)", one_line(listing))

    # UWP 应用启动后控件树是逐步出现的：等到数字键就绪再继续
    deadline = time.time() + 12
    snap = ""
    while time.time() < deadline:
        snap = d.snap(app, max_nodes=200)
        if 'button "七"' in snap and 'button "等于"' in snap:
            break
        time.sleep(0.4)
    else:
        raise AssertionError("计算器控件树未就绪：%s" % one_line(snap, 240))
    log("calc.snapshot", "首行: " + snap.splitlines()[0] + " / 节点行数 %d" % len(snap.splitlines()))
    seven, _ = find_node(snap, "button", "七")
    plus, _ = find_node(snap, "button", "加")
    eight, _ = find_node(snap, "button", "八")
    equals, _ = find_node(snap, "button", "等于")
    for ref in (seven, plus, eight, equals):
        log("act.click", one_line(d.act("click", ref)))
    snap = d.snap(app, max_nodes=200)
    assert "显示为 15" in snap, snap
    log("check", "计算器 7 + 8 = 15 计算成功（复用同一快照 ref 连续 4 次点击）")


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
    args = parser.parse_args()

    # 接管确认弹窗会等人点 10s：e2e 全程走自动允许（MCP 子进程继承本进程环境变量）
    os.environ["DENN_CONSENT"] = "0"

    sandbox = start_sandbox()
    mgr = mcp_bridge.scoped_manager(UAC_ROOT, only={SERVER})
    try:
        st = mgr.status()
        log("uac.status", str(st))
        schemas = mgr.schemas()
        names = [s["function"]["name"] for s in schemas]
        log("uac.schemas", ", ".join(names))
        for s in schemas:
            f = s["function"]
            log("schema", "%s(%s)" % (f["name"], ", ".join(sorted((f.get("parameters") or {}).get("properties", {})))))
        assert names == [PREFIX + n for n in ("status", "list_windows", "snapshot", "act", "pause", "resume", "capture", "session_resume")], names

        d = Driver(mgr)
        log("tool.status", one_line(d.call("status")))
        log("tool.list_windows(靶场)", one_line(d.call("list_windows", {"app": "靶场"})))

        # pause / resume：共享暂停态 —— 暂停后只读 snapshot 放行、act 被拒 PAUSED_BY_USER，恢复后可正常操作
        log("tool.pause", one_line(d.call("pause", {"reason": "e2e", "seconds": 120})))
        paused_status = d.call("status")
        assert "control: paused" in paused_status, paused_status
        snap_while_paused = d.call("snapshot", {"app": "靶场", "max_nodes": 60})
        edit_ref, _ = find_node(snap_while_paused, "edit")
        blocked = mgr.call(PREFIX + "act", {"kind": "set_value", "ref": edit_ref, "text": "should be blocked"})
        assert not blocked.get("ok") and "PAUSED_BY_USER" in (blocked.get("content") or ""), blocked
        log("pause.act_blocked", one_line(blocked.get("content")))
        log("pause.wait_allowed", one_line(d.call("act", {"kind": "wait", "ms": 1}).splitlines()[0]))
        log("tool.resume", one_line(d.call("resume", {})))
        assert "control: active" in d.call("status")
        log("check", "pause → act 被拒 PAUSED_BY_USER → resume 往返 OK")

        exercise_sandbox(d)
        exercise_calculator(d)

        # session_resume：同一 MCP 会话里恢复最近保存的会话（应回到当前窗口）
        t = time.perf_counter()
        resumed = d.call("session_resume", {})
        log("tool.session_resume", "%.0fms | %s" % ((time.perf_counter() - t) * 1000, one_line(resumed.splitlines()[0], 140)))
        assert resumed.startswith("resumed session "), resumed
        assert "计算器" in resumed and "[e" in resumed, resumed.splitlines()[-3:]

        # capture：整屏 PNG + 录屏黄框开关
        import struct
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
        log("check", "capture screenshot PNG 已生成：%dx%d %d bytes" % (w, h, os.path.getsize(shot_path)))

        avg = lambda xs: sum(xs) / len(xs) if xs else 0.0
        log("timing", "snapshot x%d 平均 %.0fms / act x%d 平均 %.0fms（含 UAC 桥子进程管道往返）" % (
            d.snapshots, avg(d.snap_ms), d.acts, avg(d.act_ms)))

        # HUD lifecycle: visible right after activity, auto-hidden after idle lingering.
        mcp_pid = None
        try:
            client = mgr._manager._servers[SERVER]["client"]
            mcp_pid = client._proc.pid
        except Exception:
            pass
        if mcp_pid:
            now_wins = visible_windows_of_pid(mcp_pid)
            log("hud.visible_now", "pid=%s 可见顶层窗口 %d 个：%s" % (mcp_pid, len(now_wins), now_wins))
            assert now_wins, "HUD 应在最后一次操作后仍然短暂可见"
            time.sleep(4.0)
            idle_wins = visible_windows_of_pid(mcp_pid)
            log("hud.after_idle", "空闲 4s 后可见顶层窗口 %d 个：%s" % (len(idle_wins), idle_wins))
            assert not idle_wins, "HUD 应在结果后自动隐藏：%s" % idle_wins
        if args.hold > 0:
            log("hold", "保持连接 %.1fs 供截图（HUD 应显示在屏幕右上角）" % args.hold)
            time.sleep(args.hold)
        log("result", "E2E OK")
    finally:
        try:
            mcp_bridge.close_all()
        except Exception:
            pass
        if sandbox.poll() is None:
            sandbox.terminate()


if __name__ == "__main__":
    main()