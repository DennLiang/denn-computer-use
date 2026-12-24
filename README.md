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
  **空闲自动隐藏**（`result` 后默认 2.5s，`DENN_HUD_LINGER_MS` 可调；MCP 启动不弹窗），不再常驻。
- **输入可视化**：只有真实鼠标/键盘输入（`pointer_click`、`type` 键盘回退、`press`/`key`）才在指针处
  画圆点 + 扩散环（点击青色 / 键盘琥珀色）；UIA 语义动作不移动光标、不画环。
  `capture_frame(on)` / `flash_capture(ms)` 预留整屏黄色边框（6px `#facc15`），供后续截图/录屏调用。

## 状态

**M1（当前，已接入 UAC 默认 MCP）**：Windows UI Automation 后端（UIA 缓存遍历）+
Win32 输入助手 + 会话持久化 `session_resume` + 右上角 HUD（空闲自动隐藏 + 真实输入 ripple + 捕获黄框）
+ stdio MCP（5 工具：`status` / `list_windows` / `snapshot` / `act` / `session_resume`）+ CLI + 单测 55 条
（纯标准库，零依赖）。

- **性能**：`IUIAutomationCacheRequest` 批量缓存遍历（单次跨进程往返取回属性与 pattern），
  动作后 80ms settle + 单次快照。实测 sandbox snapshot 935→197ms、act 1012→484ms；
  计算器 snapshot 233ms、act 470ms（详见 `docs/design.md`「缓存遍历」）。
- **指针轨迹**：只有显式 `pointer_click` 才移动系统光标，默认 120ms ease-out 轨迹
  （`instant=true` 跳过）；`click` / `set_value` 等语义动作一律不碰鼠标。
- **会话恢复**：`snapshot`/`act` 后自动持久化到 `%DENN_STATE_DIR%`（默认 `~/.denn-computer-use/sessions`，
  最多 20 条）；`session_resume` 按 `window_id`（兜底 app/title）重绑窗口并返回新快照。

**给 AI 的指导**：`skills/denn-computer-use/SKILL.md`（同一份安装在 `universal_ai_console/skills/denn-computer-use/SKILL.md`）——
vdesk vs computer-use 路由决策、多对话并行约定、能力声明与降级阶梯、标准操作循环。

## 快速开始

Windows + Python 3.9+（本机用 `C:\Program Files\Python39\python.exe`），纯标准库：

```powershell
cd "D:\ai projects\denn-computer-use"

# 内存演示（不触达真实桌面）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use demo

# 带右上角半透明 HUD 的演示（约 8 秒）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use demo --hud

# 只看 HUD 效果（加 --effects 同时演示圆点 ripple 与整屏黄色捕获边框）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use hud-preview --seconds 3 --effects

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
  session.py         Session：snapshot / act(refresh+diff) / ref 校验 / HUD 事件 / resume
  session_store.py   会话 JSON 持久化（原子写、最多 20 条）
  mcp_server.py      stdio MCP（status / list_windows / snapshot / act / session_resume）
  ladder.py          快慢阶梯 Tier 与路由策略（surface → HUD 模式标签）
  hud.py             半透明右上角 HUD（空闲自动隐藏）+ 真实输入圆点/扩散环 + 整屏黄色捕获边框；NullHud/RecordingHud
  cli.py             denn-cu CLI（demo / snapshot / backends / hud-preview）
  backends/
    base.py          Backend 抽象接口
    fake.py          内存演示后端（Demo Notes）
    uia.py           Windows UI Automation 后端（缓存遍历 + 语义动作 + 窗口消息兜底）
    _win32.py        Win32 助手：真实点击 / 缓动指针 / 键盘输入
tools/
  uia_sandbox.py     组件靶场（多类 Win32/Tk 控件，供 e2e 操纵验证）
  uac_mcp_e2e.py     UAC MCP 端到端脚本（5 工具全链路 + session_resume）
tests/               纯 unittest
docs/
  design.md          设计：对象模型、协议、错误码、阶梯、后端要点、里程碑
  references.md      参考项目与借鉴条款
```

## 文档

- [docs/design.md](docs/design.md)
- [docs/references.md](docs/references.md)
- [skills/denn-computer-use/SKILL.md](skills/denn-computer-use/SKILL.md) —— 给 AI 的使用指导（工具选择、并行约定、能力声明、操作循环）

## 和 vdesk / universal_ai_console 的关系

- **vdesk**（`D:\ai projects\vdesk`）：桌面空间与宿主——隐藏桌面、抓帧、UIA/UIA2 树、
  CDP 会话、键鼠投递。denn 既可以跑在当前桌面，也可以跑在 vdesk 的隐藏桌面里。
- **universal_ai_console**：规划器 / 大脑 / UI 入口，通过 CLI 或 MCP（M3）调用 denn。
- **Freefall / Skydive**：竞品参考，denn 只做其中「眼睛和手」那一层，不做模型和语音。