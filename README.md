# denn-computer-use

控件树优先的 computer-use 底座（眼睛和手，不含模型）。

给 Console / Claude Code / Codex 这类 agent 提供统一的「观察 → 操作 → 验证」会话：
优先读无障碍控件树（Windows UI Automation / Chrome DevTools），读不到时按阶梯退化到
窗口消息、截屏视觉，最后拒绝。默认 headless：不移动真实光标、不抢前台焦点。

> 包名 `denn_computer_use`，命令 `denn-cu`，仓库 **private**。

## 定位

- **没有脑子**：不内置模型、不做规划、不记记忆。`snapshot` 给出带短 ref 的精简控件树，
  调用方模型决定下一步；`act` 按 ref 执行并返回新的 snapshot + diff。
- **语义优先**：能读控件树就不看像素；能 `click`（Invoke）/ `set_value` 就不动鼠标。
- **ref 绑定快照**：ref 只属于生成它的 snapshot。旧快照的 ref 一律 `REF_OUT_OF_SNAPSHOT`，
  查不到就 `NOT_FOUND`；后端执行前重定位失败是 `STALE_REF`。绝不猜。
- **快慢阶梯**：`programmatic`（零模型）→ `semantic`（UIA / CDP DOM·AX，同属一档）→
  `window_message` → `vision` → `refuse`。详见 `docs/design.md`。
- **HUD**：操作时在屏幕右上角显示半透明只读小窗，展示当前模式与最近操作、结果（`--hud`）。

## 状态

**M0（当前）**：仓库骨架 + 数据模型（Snapshot / Node / ref / Action / ActResult / diff）+
Session + Fake 后端 + HUD（Tk 半透明右上角小窗）+ CLI demo + 单测（纯标准库，零依赖）。

**M1（下一步）**：Windows UI Automation 后端（参考 vdesk `vdesk_uia2.py` 与
vercel-labs/agent-desktop）——真实 `snapshot` / `click` / `set_value` / `type`，带 stale 复检。

## 快速开始

Windows + Python 3.9+（本机用 `C:\Program Files\Python39\python.exe`），纯标准库：

```powershell
cd "D:\ai projects\denn-computer-use"

# 内存演示（不触达真实桌面）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use demo

# 带右上角半透明 HUD 的演示（约 8 秒）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use demo --hud

# 只看 HUD 效果
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use hud-preview --seconds 3

# snapshot（JSON 信封）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use snapshot --app "Demo Notes" --json

# 单测
& "C:\Program Files\Python39\python.exe" -m unittest discover -s tests -v
```

## 目录结构

```
denn_computer_use/
  __init__.py / __main__.py
  errors.py          统一错误码（DennError）
  models.py          Node / Snapshot / Ref / Action / ActResult / SnapshotDiff
  session.py         Session：snapshot / act(refresh+diff) / ref 校验 / HUD 事件
  ladder.py          快慢阶梯 Tier 与路由策略（surface → HUD 模式标签）
  hud.py             半透明右上角 HUD：Tk 线程 + 点击穿透 + NullHud/RecordingHud
  cli.py             denn-cu CLI（demo / snapshot / backends / hud-preview）
  backends/
    base.py          Backend 抽象接口
    fake.py          内存演示后端（Demo Notes）
tests/               纯 unittest
docs/
  design.md          设计：对象模型、协议、错误码、阶梯、后端要点、里程碑
  references.md      参考项目与借鉴条款
```

## 文档

- [docs/design.md](docs/design.md)
- [docs/references.md](docs/references.md)

## 和 vdesk / universal_ai_console 的关系

- **vdesk**（`D:\ai projects\vdesk`）：桌面空间与宿主——隐藏桌面、抓帧、UIA/UIA2 树、
  CDP 会话、键鼠投递。denn 既可以跑在当前桌面，也可以跑在 vdesk 的隐藏桌面里。
- **universal_ai_console**：规划器 / 大脑 / UI 入口，通过 CLI 或 MCP（M3）调用 denn。
- **Freefall / Skydive**：竞品参考，denn 只做其中「眼睛和手」那一层，不做模型和语音。