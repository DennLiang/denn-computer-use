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
- **HUD**：操作时在屏幕右上角显示半透明只读小窗（黑色底 `alpha=0.66`，`DENN_HUD_ALPHA` 可调），展示会话身份徽标/强调色、当前模式与最近操作、结果；**启动不显示、空闲自动隐藏**（`result` 后默认 2.5s，`DENN_HUD_LINGER_MS` 可调）；驱动期间屏幕四边有**彩虹呼吸 glow**（4 边色相错开 90° 缓转）。所有 HUD 窗口使用 `WDA_EXCLUDEFROMCAPTURE` 排除出截图/录屏。
- **操作可视化**（真实输入才出现，UIA 语义动作只亮高亮框、不碰鼠标）：
  - 点击/按键：指针处软边扩散 ripple（click 青 `#38bdf8` / keys 琥珀 `#fbbf24`，多层渐变淡出）+ keycap 键帽胶囊（`Ctrl + S`）/ typing 输入胶囊；
  - 语义动作：`act` 成功后目标元素的渐变高亮框（click / set_value / toggle 等随动作着色）；
  - 截图/录屏：`capture` MCP 工具（`screenshot` / `start` / `stop`）与 `denn-cu screenshot` 命令；捕获时整屏 16px 黄色渐变边框（外 4px 实心 `#fde047` + 4 段点阵淡出），`start` 期间持续显示。

## 状态

**M1（当前，已接入 UAC 默认 MCP）**：Windows UI Automation 后端（UIA 缓存遍历）+
Win32 输入助手 + 会话持久化 `session_resume` + 右上角 HUD（空闲自动隐藏、身份色、彩虹呼吸 glow、
软边 ripple、keycap/typing 胶囊、语义动作高亮、整屏黄色渐变捕获边框、截屏排除）+
纯标准库截屏 `capture.py` + stdio MCP（8 工具：`status` / `list_windows` / `snapshot` / `act` /
`pause` / `resume` / `capture` / `session_resume`）+ CLI + 单测 105 条（纯标准库，零依赖）。

- **人机冲突控制（M1.3）**：
  - **暂停 / 恢复**：全局热键 `Ctrl+Alt+P`（被占用时自动回退 `Ctrl+Alt+Shift+P` → `Ctrl+Alt+F9` → `Ctrl+Shift+F10`，
    实际生效键见 `status` 的 `hotkey:` 行与 HUD 横幅）、CLI `denn-cu pause [--reason ..] [--seconds N]` / `denn-cu resume`、
    MCP 工具 `pause` / `resume`。暂停态写共享文件 `%DENN_STATE_DIR%/control.json`，所有 MCP 会话生效；暂停时
    除 `act kind=wait` 与只读工具外一律返回 `PAUSED_BY_USER`，HUD 常驻「● 已暂停」。
  - **接管确认**：AI 做真实键鼠动作（`type` / `press` / `key` / `pointer_click`，`set_value` 退化键盘输入）前
    弹置顶窗「AI 请求接管鼠标/键盘」：允许 / 拒绝，10s 无人点击自动允许；倒计时内人动键鼠 → `USER_CONTROL`，
    拒绝 → `CONTROL_DENIED`，弹窗失败 → `CONTROL_UNAVAILABLE`；允许后进入控制期不再重复弹窗，直到人动键鼠收回
    或暂停。详见 `docs/design.md` §16。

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

# 只看 HUD 效果（加 --effects 同时演示 ripple、keycap、元素高亮、整屏黄色边框）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use hud-preview --seconds 3 --effects

# 截全屏到 PNG（默认存到状态目录 captures/，可用 --out 指定）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use screenshot --out var\shot.png

# snapshot（JSON 信封）
& "C:\Program Files\Python39\python.exe" -X utf8 -m denn_computer_use snapshot --app "Demo Notes" --json

# 单测
& "C:\Program Files\Python39\python.exe" -m unittest discover -s tests -v
```

## 环境开关

| 变量 | 默认 | 说明 |
|---|---|---|
| `DENN_HUD` | MCP 默认开 | `0` 全关 HUD |
| `DENN_HUD_LINGER_MS` | `2500` | 最后一条结果后停留多久自动隐藏 |
| `DENN_HUD_ALPHA` | `0.66` | 面板底色不透明度（0.35–0.95） |
| `DENN_HUD_EXCLUDE` | `1` | `WDA_EXCLUDEFROMCAPTURE` 把 HUD/特效排除出截图与录屏（预览截图时设 `0`） |
| `DENN_HUD_EFFECTS` | `1` | 总开关；`DENN_HUD_RIPPLE/FRAME/KEYCAP/HIGHLIGHT/GLOW=0` 单独关闭 |
| `DENN_HUD_LABEL` / `DENN_HUD_ACCENT` | 自动 | 身份标签/强调色；默认取 `VDESK_NAME`/`VDESK_PORT` 或 session id 后 4 位 + 稳定色板 |
| `DENN_CAPTURE_DIR` | 状态目录 `captures/` | `capture screenshot` 默认输出目录 |
| `DENN_CONSENT` | uia 开 / fake 关 | `0` 关闭接管弹窗（自动允许，e2e 用），`1` 强制开 |
| `DENN_CONSENT_COUNTDOWN` | `10` | 接管确认倒计时秒数；`0` = 不问直接允许 |
| `DENN_CONSENT_IDLE` | `10` | 被拒 / `USER_CONTROL` 后需用户空闲多少秒才会再次弹窗 |
| `DENN_PAUSE_HOTKEY` | 自动回退链 | 指定暂停热键（如 `ctrl+alt+p`）；不设则依次尝试 `ctrl+alt+p` → `ctrl+alt+shift+p` → `ctrl+alt+f9` → `ctrl+shift+f10` |
| `DENN_STATE_DIR` | `~/.denn-computer-use` | 共享状态目录：`control.json`（暂停态）、`sessions/`、`captures/` |

## 目录结构

```
denn_computer_use/
  __init__.py / __main__.py
  errors.py          统一错误码（DennError）
  models.py          Node / Snapshot / Ref / Action / ActResult / SnapshotDiff
  session.py         Session：snapshot / act(refresh+diff) / ref 校验 / HUD 事件 / 暂停与接管守卫
  session_store.py   会话 JSON 持久化（原子写、最多 20 条）
  control.py         共享暂停态 control.json（读/写/描述/HUD 横幅）
  consent.py         接管确认判定：DialogConsent / AutoConsent / 用户输入空闲检测
  consent_dialog.py  独立 Tk 子进程：允许/拒绝弹窗（10s 倒计时，退出码 10/11/12）
  hotkey.py          全局暂停热键（RegisterHotKey + PeekMessage 轮询线程，自动回退候选键）
  mcp_server.py      stdio MCP（status / list_windows / snapshot / act / pause / resume / capture / session_resume）
  ladder.py          快慢阶梯 Tier 与路由策略（surface → HUD 模式标签）
  hud.py             半透明右上角 HUD + 彩虹呼吸 glow + 软边 ripple / keycap / 元素高亮 / 黄色渐变边框；NullHud/RecordingHud
  capture.py         纯标准库 GDI 截屏 → PNG（GetDIBits + zlib）
  cli.py             denn-cu CLI（demo / snapshot / backends / hud-preview / screenshot / pause / resume）
  backends/
    base.py          Backend 抽象接口
    fake.py          内存演示后端（Demo Notes）
    uia.py           Windows UI Automation 后端（缓存遍历 + 语义动作 + 窗口消息兜底）
    _win32.py        Win32 助手：真实点击 / 缓动指针 / 键盘输入 / 输入观测与 keycap 文案
tools/
  uia_sandbox.py     组件靶场（多类 Win32/Tk 控件，供 e2e 操纵验证）
  uac_mcp_e2e.py     UAC MCP 端到端脚本（8 工具全链路 + pause/resume + capture + session_resume）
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