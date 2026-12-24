# denn-computer-use 协作约定

## 是什么

控件树优先的 computer-use 底座（眼睛和手，**不含模型**）。规划循环在调用方
（Console / Claude Code / Codex）。仓库是 private 的。

## 常用命令（Windows / 纯标准库零依赖）

```powershell
$py = "C:\Program Files\Python39\python.exe"
& $py -X utf8 -m denn_computer_use demo            # 内存演示
& $py -X utf8 -m denn_computer_use demo --hud      # 带右上角半透明 HUD
& $py -X utf8 -m denn_computer_use hud-preview     # 只看 HUD
& $py -X utf8 -m denn_computer_use snapshot --app "Demo Notes" --json
& $py -m unittest discover -s tests -v             # 单测
```

代码保持 Python 3.9+ 可运行；M1 之前不引第三方依赖（UIA 后端走 ctypes，参考
`D:\ai projects\vdesk\vdesk\vdesk_uia2.py`）。

## 硬规则（改代码时遵守）

1. **不内置模型 / 不调 LLM / 不做规划**：只做观察、动作、校验。
2. **ref 绑定 snapshot**：带 `@sid:` 的 ref 只能在当前 snapshot 上 act，否则
   `REF_OUT_OF_SNAPSHOT`；查不到 `NOT_FOUND`；后端执行前重定位对不上 `STALE_REF`；
   多窗口歧义 `AMBIGUOUS_TARGET`。不模糊匹配、不猜坐标。
3. **默认 headless**：不移动真实光标、不抢前台；headed 必须显式开启。
4. **输入前先校验**：target guard（对 live tree 重解析）与 layout guard（窗口动过、
   被遮挡就不发输入）。校验失败不发任何输入。
5. **act 默认 refresh=True**：动作后重新 snapshot 同一请求并返回 diff；失败返回
   `ok=false + error.code`，不抛异常（只有 `INVALID_ARGS` 这类调用错误才 raise）。
6. **语义优先、按阶梯退化**：UIA 树 / CDP DOM·AX 是同一档（semantic），不是快慢关系；
   真正的慢层是截屏视觉。见 `ladder.py` 与 `docs/design.md`。
7. **HUD 只读**：右上角、半透明、点击穿透、不抢焦点；HUD 出错不能影响 Session。
8. 先改 `docs/design.md` 再改实现；参考来源记在 `docs/references.md`。

## 目录

- `denn_computer_use/models.py` — Node / Snapshot / ref / Action / ActResult / SnapshotDiff
- `denn_computer_use/session.py` — snapshot / act / resolve / diff / HUD 事件
- `denn_computer_use/ladder.py` — Tier、plan_route、HUD 模式标签
- `denn_computer_use/hud.py` — TkHud（Tk 线程 + Win32 点击穿透）、RecordingHud、NullHud
- `denn_computer_use/backends/base.py` — Backend 接口；`fake.py` — 内存演示后端
- `denn_computer_use/cli.py` — denn-cu CLI
- `docs/design.md`、`docs/references.md`