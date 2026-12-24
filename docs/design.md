# denn-computer-use 设计

更新时间：2026-12-24 · 状态：M0（骨架）

## 1. 目标 / 非目标

**目标**：给任意 agent 提供「观察 → 操作 → 验证」的桌面接口。

- 优先无障碍控件树（Windows UI Automation / Chrome DevTools），按快慢阶梯退化；
- 默认 headless：不移动真实光标、不抢前台焦点；
- ref 严格绑定快照，过期/歧义/不支持一律报错，不猜；
- 每个动作返回 `ok / effects / diff / error`，调用方可验证；
- 观察与操作时在屏幕右上角显示只读 HUD（当前模式 + 操作过程）。

**非目标**：

- 不内置模型、不做规划、不做记忆（planner 在 Console / Claude Code / Codex）；
- 不内置语音（ASR/TTS 由 Console 负责）；
- 不把截屏视觉当主路径（只在 M4 做兜底）；
- 不做跨平台抽象（Windows-first；macOS/Linux 以后按同一 Backend 接口加）。

## 2. 快慢阶梯

| Tier | 包含 | 说明 | 依据 |
| --- | --- | --- | --- |
| 1 `programmatic` | CLI、URL、深链、快捷键 | 零模型、不找控件；能不碰 GUI 就不碰 | HCU 代码通道 / Tachyhand rule rungs |
| 2 `semantic` | **UIA 控件树**（原生）、**CDP DOM·AX**（Chrome/Electron） | 同属一档「文本语义」，按窗口分派而不是按快慢排队 | agent-desktop、HCU、deskref（CDP 比纯视觉路径网页耗时 −64%/−88%） |
| 3 `window_message` | PostMessage、定向键鼠 | 树里有元素但 UIA pattern 不支持时 | Tachyhand pixel lane、Freefall 后台消息 |
| 4 `vision` | 截屏 + numbered boxes / OCR / 坐标点击 | 只给 canvas、自绘控件、远程桌面；必须带 guard | Tachyhand vision rung、HCU GUI 通道 |
| 5 `refuse` | — | 无法验证目标状态就不点，报错让上层换路 | HCU layout guard |

路由策略见 `denn_computer_use/ladder.py::plan_route`（M0 只定义策略，运行时切换随后端落地）。

## 3. 核心对象

### 3.1 Snapshot

一次观察 = 一个窗口的精简视图。`snapshot_id` 由 Session 生成（`s` + 8 位 hex）。

```json
{
  "snapshot_id": "s3f9ab21c",
  "surface": "uia",
  "app": "Notepad",
  "window_id": "w-1a2b",
  "title": "无标题 - 记事本",
  "nodes": [
    {"ref": "e1", "role": "window", "name": "无标题 - 记事本", "depth": 0, "window_id": "w-1a2b"},
    {"ref": "e2", "role": "edit", "name": "文本编辑区", "value": "", "key": "edit-doc",
     "automation_id": "edit-doc", "states": ["enabled", "focused"],
     "actions": ["set_value", "type", "focus"], "bounds": [12, 80, 800, 500],
     "parent": "e1", "depth": 1, "window_id": "w-1a2b"}
  ],
  "complete": true
}
```

Node 字段：

| 字段 | 说明 |
| --- | --- |
| `ref` | 快照内短号：`e1`、`e2`…（只在所属 snapshot 内有效） |
| `role` | 归一化角色：`window` / `edit` / `button` / `text` / `listitem` / `document` … |
| `name` | 可读名称（UIA Name / DOM 文本） |
| `value` | 当前值（编辑框内容等，可选） |
| `key` | 后端稳定身份（用于 diff 与重定位，如 UIA runtime id 或 DOM backendNodeId） |
| `automation_id` | UIA AutomationId / DOM id（可选） |
| `states` | `enabled`、`focused`、`checked`、`expanded`、`selected`、`offscreen`、`password`、`disabled` |
| `actions` | 支持的语义动作名列表 |
| `bounds` | `[x, y, w, h]` 屏幕坐标（可选） |
| `parent` / `depth` | 树结构 |
| `extra` | 后端私有（UIA path 等），不保证稳定 |

### 3.2 ref 规则

- 裸 ref：`e12`，只在**当前快照**上有效（Session 自动绑定 `self.current`）。
- 限定 ref：`@s3f9ab21c:e12`，携带快照号。
- 带 `@sid:` 的 ref 若 `sid != current.snapshot_id` → 动作直接拒绝：`REF_OUT_OF_SNAPSHOT`
  （`take a new snapshot`）。历史快照只在 `Session.resolve(ref, for_act=False)` 里可查。
- 当前快照里没有该局部号 → `NOT_FOUND`；格式错 → `INVALID_ARGS`。
- 后端执行前对 live tree 重新定位，对不上快照 → `STALE_REF`（M1 起）。

### 3.3 Action

`{"kind": "...", "ref": "e12", "text": "...", <args>}`

| kind | 参数 | 含义 |
| --- | --- | --- |
| `click` | `ref` | 语义点击 / Invoke |
| `set_value` | `ref`, `text` | 整体替换值（headless 首选） |
| `type` | `ref`, `text` | 在光标处插入 / 追加 |
| `focus` | `ref` | 聚焦元素 |
| `press` | `ref`(可空), `keys: ["ctrl","s"]` | 按键组合 |
| `key` | `ref`(可空), `key: "enter"` | 单键 |
| `toggle` / `check` / `uncheck` | `ref` | 开关类控件（能验证状态的优先用 check/uncheck） |
| `select` | `ref` | 选择列表项 / 标签 |
| `expand` / `collapse` | `ref` | 展开 / 收起 |
| `scroll` | `ref`(可空), `direction`, `amount` | 滚动 |
| `wait` | `ms` | 等待（不需要 ref） |
| `pointer_click` | `x`, `y` | 坐标点击；仅 headed 模式 |

### 3.4 ActResult

```json
{
  "ok": true,
  "action": {"kind": "set_value", "ref": "e2", "text": "buy milk"},
  "effects": ["value: \"\" -> \"buy milk\""],
  "error": null,
  "snapshot_id": "s4a1c9d20",
  "diff": {
    "empty": false,
    "added": [], "removed": [],
    "changed": [
      {"key": "note-edit", "ref": "e2", "role": "edit", "label": "Note",
       "fields": {"value": ["", "buy milk"]}},
      {"key": "status-text", "ref": "e5", "role": "text", "label": "Unsaved changes",
       "fields": {"name": ["Ready", "Unsaved changes"]}}
    ]
  }
}
```

- `act(refresh=True)`（默认）：动作成功后重新 snapshot 同一请求，`snapshot_id` 是新快照，
  `diff` 是动作前 → 动作后的差异；调用方拿新 ref 继续。
- `act(refresh=False)`：不重新观察，`snapshot_id` 仍是动作前的快照。
- 执行失败：`ok=false`、`error={code,message,details,retry_safe}`，不抛异常。
  只有调用错误（`INVALID_ARGS`、无快照）才 raise `DennError`。

### 3.5 错误码

| code | 含义 | retry_safe |
| --- | --- | --- |
| `INVALID_ARGS` | 参数/格式错（调用方 bug） | 否（raise） |
| `NOT_FOUND` | 窗口/ref 不存在 | 否 |
| `STALE_REF` | 元素/窗口在动作前已变化（后端重定位失败） | 否（重拍快照） |
| `REF_OUT_OF_SNAPSHOT` | ref 属于旧快照 / 还没有快照 | 否（重拍快照） |
| `AMBIGUOUS_TARGET` | 多窗口/多元素匹配 | 否（指定 window_id） |
| `NOT_SUPPORTED` | 该元素/后端不支持该动作 | 否 |
| `DISABLED` | 元素已禁用 | 否 |
| `PAUSED_BY_USER` | 桌面控制被暂停（热键 `Ctrl+Alt+P` / `pause` 工具 / CLI）；除 `wait` 与只读工具外全部拒绝 | 否（等 `resume`） |
| `CONTROL_DENIED` | 接管确认弹窗被用户点「拒绝」或关窗 | 否 |
| `USER_CONTROL` | 用户在确认倒计时期间动了键鼠，或刚拒绝/还在用桌面（未空闲）——控制权归用户 | 否（等用户空闲） |
| `CONTROL_UNAVAILABLE` | 接管确认弹窗无法显示（fail closed） | 否 |
| `BLOCKED_BY_POLICY` / `NEEDS_CONFIRM` | 安全门拦截（M3） | 否 |
| `TIMEOUT` / `BUDGET_EXCEEDED` | 后端调用超时 / 节点预算用尽 | 视情况 |
| `BACKEND_UNAVAILABLE` | 后端未实现或环境不可用 | 否 |
| `INTERNAL` | 未预期错误 | 否 |

## 4. 会话不变量

1. 先 `snapshot` 后 `act`；没有快照时 `act` 抛 `REF_OUT_OF_SNAPSHOT`。
2. ref 只在所属快照内有效；历史快照只读。
3. `act` 默认 `refresh=True`，返回新快照号与 diff。
4. 默认 headless；headed 必须显式开启（M1）。
5. 任何输入前做 target guard + layout guard（M1）。
6. 后端无状态：不跨调用缓存元素句柄；每次从窗口根重新定位。
7. 没有模型调用；HUD 失败不影响会话。

## 5. Backend 接口

```python
class Backend(ABC):
    name: str
    surfaces: tuple[Surface, ...]

    def list_windows(self) -> list[WindowInfo]: ...
    def snapshot(self, *, window_id=None, app=None, interactive_only=False,
                 skeleton=False, max_nodes=200, root=None) -> Snapshot: ...  # snapshot_id 留空
    def act(self, action: Action, target: Node | None, snapshot: Snapshot) -> Sequence[str]: ...
```

`FakeBackend` 是内存演示后端（Demo Notes：`e2` 编辑框、`e3` Save、`e4` Clear、`e5` 状态文本），
用于跑通 Session / ref / diff / HUD / CLI 与单测。

## 6. Windows UIA 后端（M1）要点

- **线程**：独立 STA 线程 `CoInitializeEx(COINIT_APARTMENTTHREADED)` + `SetThreadDesktop`
  （跑在 vdesk 隐藏桌面时必须；当前桌面可省）；所有 COM 调用都在该线程；元素不跨调用缓存。
- **采集**：`IUIAutomation` + `ControlViewWalker`；读 ControlType、Name、AutomationId、Value、
  IsEnabled、IsOffscreen、HasKeyboardFocus、IsPassword、BoundingRectangle、SupportedPatterns。
- **剪枝**：按深度 + `max_nodes` 预算；保留「可操作 + 有文本 + 祖先」；`skeleton` 只留容器；
  窗口用 `window_id = "hwnd:%x" % hwnd`（并记 pid / 进程名 / 标题供 `--app` 过滤）。
- **超时**：`IUIAutomation2::put_ConnectionTimeout / put_TransactionTimeout`（或线程侧超时）；
  超时返回 `TIMEOUT`，不阻塞 Session。
- **ref / 重定位**：node.extra 存 UIA 路径（子索引链）+ runtime id；`act` 前重新走树定位，
  比对 role / name / automation_id / bounds（±1pt），对不上 → `STALE_REF`。
- **动作映射**：
  - `click` → `InvokePattern.Invoke`；无 Invoke 时退 `SelectionItemPattern.Select` /
    `TogglePattern.Toggle` / `LegacyIAccessible.DoDefaultAction`；再不行 → `NOT_SUPPORTED`（或 headed 坐标点击）。
  - `set_value` → `ValuePattern.SetValue`（只读框 → `NOT_SUPPORTED`）。
  - `focus` → `SetFocus()`；`toggle/check/uncheck` → `TogglePattern`；`select` → `SelectionItemPattern.Select`；
    `expand/collapse` → `ExpandCollapsePattern`；`scroll` → `ScrollPattern` / `ScrollItemPattern.ScrollIntoView`。
- **参考实现**：`D:\ai projects\vdesk\vdesk\vdesk_uia2.py`（纯 ctypes 的 IUIAutomation 通道，733 行，
  已验证可用）；新后端不要直接 import vdesk，按相同思路独立成 `backends/windows_uia.py`。

## 7. CDP 后端（M2）要点

- 只对带 `--remote-debugging-port` 的 Chromium/Electron 生效；`/json/list` 发现页面，WebSocket 复用连接。
- 观察：`Accessibility.getFullAXTree`（或 `DOMSnapshot.captureSnapshot` + `DOM.describeNode`）压成同构 Node；
  ref 用统一 `eN`（一个窗口一种 surface）。
- 动作：`DOM.resolveNode` + `Runtime.callFunctionOn`（`el.click()` / focus / value setter + input 事件），
  或 `Input.dispatchMouseEvent` / `Input.insertText`。
- 与 UIA 同属 `semantic` 档；目标：同一 snapshot 里原生 + 网页统一编号（先分窗口快照也可接受）。

## 8. 视觉兜底（M4）

仅当 semantic 树为空 / 不可操作时：截屏（可复用 vdesk frame API）+ numbered boxes / OCR；
像素点击前必须 guard：窗口未移动、未被遮挡、目标处像素未变、用户 2s 未动键鼠；否则 `REFUSE`。

## 9. HUD（状态小窗）

**需求**：操作时在屏幕右上角显示半透明小窗，让使用者知道当前用什么模式、正在做什么、结果如何。

- 位置：屏幕右上角（宽 380px，边距 18px），无边框、`-topmost`、`alpha≈0.66`（M1.1 为 0.86，M1.2 起更透，见第 15 节）；
- **只读、点击穿透、不抢焦点**：Win32 扩展样式 `WS_EX_LAYERED | WS_EX_TRANSPARENT |
  WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`；不拦截鼠标键盘；
- 内容：
  - 标题 + 状态点（`● 待命 / 观察中 / 执行中 / 完成 / 拒绝`）
  - **当前模式**：`surface` 映射（`演示 Fake`、`控件树 UIA`、`控件树 CDP`、`窗口消息 Win32`、`截屏视觉`）
  - **当前操作**：最近一条事件文本（观察 / 动作 / 结果）
  - 最近 7 条带时间戳的日志（成功绿色、拒绝红色）
  - 脚注：`只读 HUD · 不接收点击 · 不抢焦点`
- 事件（`HudEvent`）：`mode`（含 surface 标签）、`action`、`result`（level: info/ok/warn/error）。
  Session 在 `snapshot()` 发 `mode`、`act()` 发 `action` → `result`；HUD 异常被吞掉，不影响会话。
- 实现：stdlib `tkinter`，独立 daemon 线程 `_run()` + `queue.Queue`，`after(60)` 轮询；
  无 Tk / 无显示自动降级为 no-op；测试用 `RecordingHud` / `NullHud`。
- 入口：`Session(hud=...)`、`denn-cu demo --hud`、`denn-cu hud-preview`；后续可加 `DENN_HUD=1` 默认开启。
- 不做：输入接收、急停（急停是全局热键 / 双击 Esc，M3 做）。

## 10. 与 vdesk / Console 的关系

- **vdesk**：桌面空间与宿主（`CreateDesktopW` 隐藏桌面、`PrintWindow` 抓帧、UIA/UIA2、CDP、键鼠）。
  denn 可以直接跑当前桌面，也可以跑在 vdesk 宿主/桌面里（`SetThreadDesktop` 跟随）。
- **Console**：大脑与 UI，经 CLI（JSON 信封）或 MCP（M3）调 denn；不直接耦合。
- 参考项目（agent-desktop / HCU / deskref / Tachyhand）见 `docs/references.md`，只借设计，不复制代码。

## 11. 里程碑

- **M0（完成）**：数据模型 / Session / Fake 后端 / HUD / CLI demo / 单测 / 文档。
- **M1**：Windows UIA 后端（snapshot / find / click / set_value / type / focus + stale 重定位 + guards），
  CLI 真实可用，记事本 / 资源管理器实测。
- **M2**：CDP 后端 + 统一 snapshot + batch / wait(diff)。
- **M3**：MCP server、安全门（deny / confirm）、双击 Esc 急停、replay 日志、`DENN_HUD=1`。
- **M4**：vdesk 集成、视觉兜底、Windows 通知/托盘。

## 12. 开放问题

- `window_id` 格式：`hwnd:XXXX` 还是自建稳定 id 映射？
- diff 默认是否比较 `bounds`（窗口移动会导致大量 changed）→ 考虑 layout 变化单列。
- batch 语义（一条命令多条动作 + 调用内等待）M2 再定。
- 统一 snapshot 里 native 与 web 的 ref 是否要前缀区分（`eN` vs `dN`）。
## 13. M1 实现要点（UIA 缓存遍历 / 性能 / session_resume / 指针轨迹）

- **UIA 缓存遍历**：`_cache_request` 建 `IUIAutomationCacheRequest`（AddProperty 9 项：
  ControlType/Name/AutomationId/ClassName/IsEnabled/IsOffscreen/IsKeyboardFocusable/IsPassword/Rect；
  AddPattern 8 个 pattern 探测）；`_root_cached`（`ElementFromHandleBuildCache`）+
  `_children_cached`（walker `GetFirstChildElementBuildCache`/`GetNextSiblingElementBuildCache`）一次性取树，
  `_prop`/`_pattern` 走 `GetCachedPropertyValue`/`GetCachedPattern`；失败回退 live 遍历，投影逐字节一致。
  `UiaBackend._win_cache` 按 window_id 复用 WindowInfo（省 EnumWindows ~11ms）。
- **延迟**：`Session.act` 动作后 `settle=0.08s` 再单次快照，`retry_delay=0.0` 默认关闭（保留可选重试）。
  实测（同脚本 A/B）：sandbox snapshot 935→197ms、act 1012→484ms；计算器 snapshot 479→233ms、act 707→470ms。
- **session_resume**：`session_store.py` 把 `session_id / window_id / app / title / snapshot_id / last_action / request`
  存到 `%DENN_STATE_DIR%`（默认 `~/.denn-computer-use/sessions/<id>.json`，原子写，最多 20 条）；
  `Session.resume()` 加载记录 → 校验 backend → 按 window_id（兜底 app/title 唯一匹配）在 `list_windows()`
  找回窗口 → 沿用旧 session_id 并返回新快照。MCP 工具 `session_resume(session_id?, max_nodes?)`。
- **指针轨迹**：`_win32.move_cursor_eased`（ease-out cubic，8 步）仅用于 `pointer_click`；
  `instant=true` 跳过缓动，`duration_ms` 默认 120、上限 2000；语义动作不移动光标。
- **capabilities**：`status` 输出 `session:` 与机器可读 `capabilities:`（actions/patterns/no_vision/no_cdp/
  mouse_free=true (except pointer_click)）。
- **给 AI 的指导**：`skills/denn-computer-use/SKILL.md`（router：程序化 > 浏览器/CDP > denn 控件树 > vdesk 隔离 > 拒绝；
  单对话主桌面、多对话并行走 vdesk）。

## 14. HUD 生命周期与输入可视化（M1.1）

- **残留根因**：UAC 进程级 `McpManager` 会长期复用 `denn_computer_use mcp` 子进程（聊天会话结束也不退出）；
  旧 `TkHud` 在启动时 `deiconify()` 并常显，导致 MCP 用完后右上角小窗一直留在屏幕上。
- **空闲自动隐藏**：`TkHud` 启动时保持 withdrawn，不显示启动 banner；收到首个 HUD 事件才 `_show()`；
  `action` 事件给 8s 安全超时，`result` 事件重置为 `linger_ms`（默认 2500ms，`DENN_HUD_LINGER_MS` 覆盖），
  到点 `_hide_panel()` withdraw；`close()` / stdin EOF 时销毁 Tk。隐藏时不接收点击、不占焦点。
- **真实输入圆点/扩散环**：`_win32` 新增 `set_input_observer(cb)` / `_observe_input(kind, x, y)`，
  只在 `real_click`（`click`）、`send_keys` / `send_text`（`keys`）时回调；`mcp_server.build_runtime`
  把它接到 `hud.ripple`（M1.2 起为 16 帧 × 24ms 软边多层 ripple，详见第 15 节）；同位置 180ms 内合并
  （ctrl+a + 文本输入只画一次）。UIA 语义动作（Invoke/Value/Selection/PostMessage）不触发 ripple，
  改为目标元素高亮框，绝不移动光标。
- **录屏/截图黄色边框**：`Hud.capture_frame(on)` / `flash_capture(ms)` 在虚拟屏幕四边画整屏黄色捕获边框
  （M1.2 起 16px 外实内渐隐渐变带，详见第 15 节；由 `capture` MCP 工具 / `denn-cu screenshot` 调用，
  `hud-preview --effects` 可预览）。
- **开关**：`DENN_HUD=0` 全关；`DENN_HUD_EFFECTS=0` 关全部特效；`DENN_HUD_RIPPLE=0` / `DENN_HUD_FRAME=0` 分别关。
- **测试**：`tests/test_hud.py`（RecordingHud effects、`_win32` observer；Tk 生命周期用例需 `DENN_TEST_GUI=1`）；
  `tools/uac_mcp_e2e.py` 末尾断言「操作后 MCP 进程有可见 HUD 顶层窗（380 宽），空闲 4s 后 0 个」。
- **参考**：见 `docs/references.md` 第 8 节（computer-use-linux indicator / agent-desktop cursor-overlay /
  niri glow / Screen Studio / Carnac / Windows 11 capture 黄框）。

## 15. HUD 视觉打磨与 5 项能力（M1.2）

- **更透 + 身份色**：`TkHud` alpha 默认 `0.66`（`DENN_HUD_ALPHA`，clamp 0.35–0.95）；`resolve_identity()`
  按优先级 `label` → `DENN_HUD_LABEL` → `VDESK_NAME`/`VDESK_PORT` → session id 后 4 位确定徽标（如 `#d773`），
  强调色按稳定 hash 从 9 色 `ACCENT_PALETTE` 选取（`DENN_HUD_ACCENT` 可覆盖）；accent 用于面板边框、
  模式胶囊、标题徽标与 footer，多对话/多 vdesk 一眼区分。
- **彩虹呼吸 glow**：面板 active 期间四边各一个 15px 渐隐色带（4 内部 band 用灰色 stipple 叠出渐变），
  色相 `(elapsed*0.36 + edge_index*0.25) % 1` 让 4 边在色环上错开 90°、约 2.8s 转一圈，alpha 随
  `0.5+0.5*sin(2π*t/1.5)` 呼吸（0.26–0.72）；仅 16 个 canvas item 更新（90ms tick），避免拖慢 Tk 主循环；
  面板隐藏时淡出并 withdraw。`DENN_HUD_GLOW=0` 关闭。
- **软边 ripple**：16 帧 × 24ms，5 层同心圆（halo / ring2 / ring1 / core / dot）配合 ease-out 半径 5→44、
  线宽渐缩与整体 alpha `(1-t)^1.5` 淡出，比实心粗环柔和；同点同 kind 180ms 内合并。
- **keycap / typing 胶囊**：`_win32.send_keys` / `send_text` 发完触发 `ripple("keys")` +
  `hud.keycap(text, kind, x, y)`；`keys_display(["ctrl","s"]) → "Ctrl + S"`，`typing_display(text)` →
  `⌨ "hello world" · 11 字`（换行显示 `⏎`，截断 22 字符）。每次重建 Toplevel 避免复用残留；
  1.1s 后自动销毁；`DENN_HUD_KEYCAP=0` 关闭。
- **语义动作元素高亮**：`Session.act` 成功后在 refresh 前，若目标有 `bounds` 且非 `pointer_click`，
  调 `hud.highlight(bounds, kind, label)`：独立 color-key 透明窗，pad=12，accent 外/中 stipple 框 +
  白色 core 框，18 帧 × 24ms（前 4 帧 alpha 0.95，之后 `(1-k)^1.6` 淡出并外扩 4px）。
  `DENN_HUD_HIGHLIGHT=0` 关闭。
- **整屏黄色渐变捕获边框**：`capture_frame(on)` / `flash_capture(ms)` 四边各一个 16px 渐变带 Toplevel：
  外 4px 实心 `#fde047`，向内 4 段 `#facc15` + gray75/gray50/gray25/gray12 stipple 透出 color-key 实现渐隐；
  alpha 4 步淡入到 0.9 / 7 步淡出；`start` 持续显示、`stop` 关闭、`screenshot` 闪 350ms。
- **截图排除**：所有 HUD 顶层窗（面板/ripple/keycap/highlight/glow/frame）创建后调用
  `SetWindowDisplayAffinity(hwnd, 0x11)`（`WDA_EXCLUDEFROMCAPTURE`），人眼可见但不出现在
  `capture` / 系统截图 / 录屏里；`DENN_HUD_EXCLUDE=0` 仅用于开发预览。
- **capture 工具**：`mcp_server.py` 新增工具 `capture(action=screenshot|start|stop, path?)`（工具顺序第 5，在 `act` 与 `session_resume` 之间）：
  `screenshot` → `flash_capture(350)` + `sleep 0.06` + `capture_screen(path)`；`capture.py` 纯标准库实现
  （`GetDC(0)` → `BitBlt SRCCOPY|CAPTUREBLT` 虚拟屏 → `GetDIBits` 32bpp → BGRA→RGB → zlib PNG），
  默认写入 `DENN_CAPTURE_DIR` 或状态目录 `captures/`，文件名 `denn-YYYYmmdd-HHMMSS-mmm.png`；
  CLI 另提供 `denn-cu screenshot [--out] [--json]`。
- **开关汇总**：`DENN_HUD_EFFECTS=0` 关全部特效；`DENN_HUD_RIPPLE/FRAME/KEYCAP/HIGHLIGHT/GLOW/EXCLUDE=0`
  单独关闭；`DENN_HUD_ALPHA` / `DENN_HUD_LABEL` / `DENN_HUD_ACCENT`；`DENN_CAPTURE_DIR`。
- **测试**：`tests/test_hud.py`（RecordingHud 记录 keycap/highlight、identity/accent、observer 文案；
  Tk 生命周期含 glow/frame alpha 断言）、`tests/test_capture.py`（PNG 编码与 Windows 真截屏）、
  `tests/test_mcp_server.py`（`capture` schema 与 screenshot/start/stop 分派）；
  `tools/uac_mcp_e2e.py` 断言 6 工具顺序并真实调用 `capture` 产出 PNG。

## 16. 人机冲突控制：暂停/恢复 + 接管确认弹窗（M1.3）

- **目标**：人不想让 AI 占用桌面时能一键叫停；AI 要接管真实鼠标键盘前先问人（允许 / 拒绝，
  10s 无人点击自动允许）；被暂停 / 被拒时返回明确失败码，AI 知道该「等等 / 停手」。
- **本期范围**：只加 `pause` / `resume` 两个 MCP 工具 + 全局热键 `Ctrl+Alt+P` +
  CLI `denn-cu pause|resume` + 侵入动作确认弹窗。自动让权（人动键鼠就拒语义动作）、
  后台/只读模式、跨进程桌面租约本期不做。
- **共享暂停态 `control.py`**：`%DENN_STATE_DIR%/control.json`（默认 `~/.denn-computer-use/control.json`，
  原子写）：`{paused, by, reason, set_at, until}`；`until` 到点自动失效（`pause --seconds N`）；
  文件缺失/损坏 = 未暂停。任何进程写同一文件，`Session.act` 每次执行前读一次。
- **入口**：
  - 全局热键默认 `Ctrl+Alt+P`（`hotkey.py`：MCP 进程内一个 `RegisterHotKey` + `PeekMessage` 轮询线程，
    不装低级键盘钩子，`DENN_PAUSE_HOTKEY` 可配）。**回退链**：未显式配置时按
    `ctrl+alt+p` → `ctrl+alt+shift+p` → `ctrl+alt+f9` → `ctrl+shift+f10` 依次尝试注册，取第一个可用的
    （实测本机 `Ctrl+Alt+P` 已被其它程序占用，RegisterHotKey 返回 1409）；全部失败则只保留轮询线程，
    降级不报错。实际生效的键会写进 `status` 的 `hotkey:` 行、MCP 启动 stderr 日志和 HUD 暂停横幅
    （`control.set_hotkey_label`，全部失败时横幅提示 `denn-cu resume`）→
    `Session.toggle_paused(by="user:hotkey")`；
  - MCP 工具 `pause(reason?, seconds?)` / `resume()`（`by=ai:pause` / `ai:resume`，返回状态文案）；
  - CLI `denn-cu pause [--reason ...] [--seconds N]` / `denn-cu resume`（`by=user:cli`）。
  - 同一个线程每 ~0.1s 检查 `control.json`：其它进程（CLI）暂停/恢复时 HUD 也能立即同步。
- **暂停语义**：`Session.act` 前置守卫 `_guard_control`：`paused` 时除 `wait` 外的所有动作
  （含 click / set_value 等语义动作）返回 `PAUSED_BY_USER`（details: `by/reason/set_at/until`）；
  只读工具 `status / list_windows / snapshot / session_resume` 与 `capture` 不受限（读不占桌面、
  不碰键鼠）。暂停时撤销已有接管同意（控制期结束，恢复后下次侵入动作重新弹窗）。
- **确认弹窗（参考 windows-mcp 0.9.x 的 `control_consent.py`，见 references 第 9 节）**：
  - 触发：`INVASIVE_KINDS = {type, press, key, pointer_click}`；另外 `set_value` 在 ValuePattern
    不可用、退化为键盘输入（`_type_via_keyboard`）时也触发——`UiaBackend.act(action, target, snapshot, guard=None)`
    把 `guard` 传到 `_type_via_keyboard` 调 `force_foreground` 之前调用，Session 传入自己的 guard。
  - `consent.py::DialogConsent`：子进程 `python -I consent_dialog.py <秒> <动作摘要> <窗口>` 弹置顶 Tk 窗
    （标题「AI 请求接管鼠标/键盘」，按钮「允许」「拒绝」，关窗 = 拒绝，倒计时 N 秒后自动允许）；
    退出码 10 allow / 11 deny / 12 timeout。
  - 判定：`allow` → 授予控制期（`_input_floor = last_input_tick() + 1s` 宽限，点击按钮本身不算
    「收回桌面」）；`timeout` 且倒计时期间 `GetLastInputInfo` 有物理输入 → `USER_CONTROL`
    （人在用桌面，控制权归用户）；`timeout` 且无输入 → 授予（无人值守）；`deny` → `CONTROL_DENIED`；
    子进程失败/超时 → `CONTROL_UNAVAILABLE`（fail closed）。
  - 控制期：同意后后续侵入动作不再弹窗；直到 `GetLastInputInfo` 的 tick 晚于我们最后一次注入输入的
    tick（人动了键鼠 = 收回桌面）或暂停 → 撤销同意，下次侵入动作重新弹窗。每次 act 成功且确实注入过
    输入后把 `_input_floor` 更新为当前 tick。
  - 拒绝冷却：被拒 / `USER_CONTROL` 后记 `_denied_at`；在用户空闲 ≥ `DENN_CONSENT_IDLE`（默认 10s）
    之前，侵入动作直接返回 `USER_CONTROL` 不弹窗（对齐 windows-mcp `idle_timeout_seconds`）。
  - 开关：`DENN_CONSENT=0` 关闭弹窗（自动允许，e2e 用）；默认 `uia` 后端开 / `fake` 后端关；
    `DENN_CONSENT=1` 强制开。`DENN_CONSENT_COUNTDOWN` 默认 10s（0 = 不问直接允许）。
  - `_win32.last_input_tick()` / `_win32.tick_now()`：`GetLastInputInfo` + `GetTickCount`（32 位回绕安全）。
- **HUD**：`Hud.set_paused(on, text)`；暂停时面板常驻（不自动隐藏）、状态标签「● 已暂停 · AI 未操作」、
  正文「⏸ 用户已暂停 AI 控制 · Ctrl+Alt+P 恢复」（其中键名替换为实际注册成功的键，如 `Ctrl+Alt+Shift+P`）；
  暂停期间停止彩虹呼吸边框（表示 AI 当前并未驱动桌面），其它事件不覆盖状态标签、不触发隐藏；恢复后还原「● 就绪」并重新开始 linger。
  `status` 增加 `control:`、`consent:`、`hotkey:`（未启动监听时为 `not started`）三行。
- **MCP**：新增工具 `pause` / `resume`（工具顺序：status, list_windows, snapshot, act, pause, resume,
  capture, session_resume）；`format_error` 给 4 个新码加 hint（`PAUSED_BY_USER`：停手等恢复、不要重试；
  `CONTROL_DENIED`：不要重试侵入动作，改用语义动作或问用户；`USER_CONTROL`：交还用户等空闲；
  `CONTROL_UNAVAILABLE`：改用语义动作）。
- **测试**：`tests/test_control.py`、`tests/test_consent.py`、`tests/test_hotkey.py`（解析）；
  `test_mcp_server` / `test_cli` / `test_hud` 增用例；`tools/uac_mcp_e2e.py` 设 `DENN_CONSENT=0`、
  断言 8 工具顺序、pause → act 被拒 → resume 往返。
