---
name: denn-computer-use
description: 当需要真正操作当前 Windows 桌面上的原生应用界面（点按钮、填表单、勾选、选下拉、读控件树/界面状态）时使用。通过 UAC 默认 MCP「denn-computer-use」（工具 mcp__denn-computer-use__status / list_windows / snapshot / act / pause / resume / capture / session_resume）以控件树优先（UI Automation 语义动作，不用鼠标、不抢焦点）；capture 负责整屏截图/录屏状态与黄色边框提示；pause/resume 供 AI 或用户叫停/恢复控制，AI 接管真实键鼠前会弹「允许/拒绝」确认窗（10s 自动允许，被拒返回 CONTROL_DENIED）。本技能同时规定：什么时候用主桌面 computer-use、什么时候改用 vdesk 虚拟桌面；多对话并行/冲突约定；暂停与接管确认的返回码处置；能力声明与降级阶梯；snapshot→act→diff 标准循环与 session_resume 断线恢复。
---

# denn-computer-use：控件树优先的桌面操作指南（给 AI 用）

`denn-computer-use` 是 UAC 的默认 MCP（`C:\Users\xl\.uac\mcp.json` 中 `enabled=true`），
工具全名：`mcp__denn-computer-use__{status,list_windows,snapshot,act,pause,resume,capture,session_resume}`。
它只做「看控件树 + 语义动作 + 校验」，**不含模型、不做规划**；规划循环在调用方。

## 1. 先选路线：什么时候用哪个工具

按优先级从上到下，能走上面就不走下面：

| 优先级 | 场景 | 用什么 |
|---|---|---|
| 1 | 有 CLI / API / 深链 / 文件能完成的 | 程序化直操（Bash/PowerShell/HTTP），**不要碰界面** |
| 2 | 网页、Electron/WebView 里的内容 | 浏览器工具 / CDP DOM·AX（比 UIA 更准）；vdesk 的 `cdp-*` 或内嵌浏览器 |
| 3 | 用户主桌面上已打开的原生 Windows 应用（Win32 / UWP / WPF / Qt / WinUI），单对话、用户没在用或可以接受界面变化 | **`denn-computer-use`（本 MCP，主桌面，UIA 控件树）** |
| 4 | 多对话同时操作 / 不想打断用户 / 会抢焦点·弹窗·全屏 / 想开干净登录态的新实例 | **vdesk 虚拟桌面**（独立隐藏桌面，自带 `uia-*`/`uia2-*` 通道，见 `skills/virtual-desktop/SKILL.md`） |
| 5 | 控件树读不到、语义动作都不支持 | 只读快照确认后如实告诉用户做不到；不要猜坐标乱点 |

**主桌面 computer-use vs vdesk 的判断口诀**：
- 「操作**用户已经开着的窗口**、要读/改它现在的内容」→ `denn-computer-use`（主桌面）。
- 「**并行**、**隔离**、**别碰用户桌面**、**要独占**」→ vdesk（一个 vdesk 宿主机 = 一个独立桌面 + 一个端口）。
- 网页一律不优先 UIA，先 CDP / 浏览器工具。

## 2. 并行与冲突约定（等价于「单例」的语义）

- 现状：**没有跨进程单例锁**。一个 MCP 进程 = 一个 Session（`session_id`、自己的 HUD、自己的快照历史）。
- 同一个物理桌面**同一时刻只允许一个对话驱动**：两个对话同时操作主桌面会互相抢前台/互相改 UI，
  对方的 ref 会失效（`REF_OUT_OF_SNAPSHOT` / `STALE_REF`）。
- 要多个对话**并行**：每个对话开自己的 vdesk 宿主（`vdesk start --name ... --port ...`），在各自桌面里干活，
  主桌面 Only One。
- 操作主桌面前自检：`list_windows` 看目标窗口标题/内容是否正在被用户使用；发现用户在动键盘鼠标或窗口
  正在变化，先 `snapshot` 只读观察、或改用 vdesk，不要硬操作。
- HUD：每个 MCP 进程在屏幕右上角显示一个只读半透明小窗（黑色底 alpha≈0.66、带会话身份徽标/强调色、当前模式/动作/结果、驱动期间四边彩虹呼吸 glow）；**启动不弹窗、空闲自动隐藏**
  （最后一次结果后约 2.5s 消失，`DENN_HUD_LINGER_MS` 可调），只有正在操作时才出现；多开仍会出现各自的 HUD，
  这正是要求并行走 vdesk 的原因之一。HUD 与特效窗口已用 `WDA_EXCLUDEFROMCAPTURE` 排除，不会出现在截图/录屏里。
- 操作可视化（自动，无需调用）：只有真实鼠标/键盘输入（`pointer_click`、`type` 键盘回退、`press`/`key`）才在
  指针处画软边扩散 ripple（点击青色 `#38bdf8` / 键盘琥珀色 `#fbbf24`，约 380ms）并弹出 keycap
  （如 `Ctrl` + `S` 键帽）/ typing 输入胶囊；UIA 语义动作不碰鼠标、不画 ripple，改为在目标元素上画渐隐高亮框。
  截图/录屏用 `capture` 工具：`action="screenshot"` 整屏闪黄框（外实内渐隐 16px）并保存 PNG 返回路径；
  `action="start"` / `"stop"` 控制持续黄框（录屏期间）。

## 2.1 人机冲突：暂停 / 恢复 与接管确认（必读）

**用户随时可以叫停**——`Ctrl+Alt+P`（若被别的程序占用会自动回退到 `Ctrl+Alt+Shift+P`，
实际生效键见 `status` 的 `hotkey:` 行）或 `denn-cu pause|resume`。暂停态写在共享文件
`control.json`，**所有 MCP 进程共享**；HUD 常驻显示「● 已暂停」。

- 遇到 `PAUSED_BY_USER`：**立即停手，不要重试、不要换动作绕过**（只读工具与 `act kind=wait` 仍可用）。
  告诉用户「已暂停，等你说继续」，用户恢复（热键 / `resume`）后再继续；暂停期间仍可 `status` 看
  `control: paused (...)`。轮询时别刷屏，隔几秒 `status` 一次或等用户消息。
- AI 也可以调 `pause(reason?, seconds?)` 主动让出桌面（如要用户先填验证码/关弹窗），
  算好秒数到点自动恢复，或事后自己 `resume()`。别用它当作操作失败的自动回退。
- **接管确认**：AI 第一次做真实鼠标键盘动作（`type` / `press` / `key` / `pointer_click`，
  以及 `set_value` 退化到键盘输入）前会弹置顶窗「AI 请求接管鼠标/键盘」：按钮「允许」「拒绝」，
  **10 秒无人点击自动允许**；倒计时期间人动了键鼠且没点 → `USER_CONTROL`；点了拒绝 → `CONTROL_DENIED`。
  - 同意后进入**控制期**：后续侵入动作不再弹窗，直到用户动键鼠收回桌面、或暂停/恢复。
  - `CONTROL_DENIED`：用户明确拒绝——**不要重试同一侵入动作**，改用纯语义动作（click/set_value/
    toggle…不碰鼠标的）；做不到就停下问用户。
  - `USER_CONTROL`：人在用桌面——把控制权让回去，不要立刻重试；等用户空闲约 10s 后再试，
    或直接问用户 / 改走 vdesk。
  - `CONTROL_UNAVAILABLE`：弹窗没弹出来（如非交互桌面）——别硬来，改用语义动作或 vdesk。
  - 想避开弹窗：优先用语义动作；`type/press/key/pointer_click` 是最后手段。`act kind=wait` 永远不弹窗。
- `status` 会多三行：`control: active | paused (...)`、`consent: off (auto-allow...) | dialog (countdown=10, idle_after_deny=10, granted=yes|no)`、
  `hotkey: ...`（未启动监听时 `not started`）。

## 3. 能力声明写在哪（机器可读 + 人读）

- **机器可读**：每次先调 `status`，读里面的 `capabilities:` 行（后端、选择器、可用动作/pattern、不支持项）与 `session:`。
  当前 UIA 后端：`actions=click,set_value,type,focus,toggle,check,uncheck,select,expand,collapse,scroll,wait,press,key,pointer_click`；
  `patterns=invoke,selectionitem,toggle,expandcollapse,value,scroll,scrollitem,text`；`no_vision=true; no_cdp=true`；
  `capture=screenshot,start,stop`。
- **人读**：本 SKILL.md（`denn-computer-use/skills/denn-computer-use/SKILL.md` 与 `universal_ai_console/skills/denn-computer-use/SKILL.md` 同源）。
- 节点级能力：`snapshot` 返回的每个节点带 `actions=... states=...`；`actions` 里没有的动作对该节点就是
  `NOT_SUPPORTED`，换动作或换路线，不要手点坐标。

## 4. 标准操作循环（务必按这个顺序用工具）

1. `status` —— 确认 backend=uia、hud、session_id、capabilities，以及 `control:`（是否被暂停 / 被谁）、
   `consent:`（弹窗开关、当前是否已授予控制期）、`hotkey:`（当前生效的暂停热键）。`control:` 显示 paused 就先别动。
2. `list_windows`（可带 `app` 子串）—— 拿 `window_id`（`w:<hex>`）、app、title、pid、bounds。
3. `snapshot` —— 选 `window_id`（或 `app`）；节点上限默认 160（5–600）。大窗口用 `interactive_only=true`
   或 `skeleton=true`；返回首行 `snapshot sXXXX ... nodes=N complete=true`，每行一个节点：
   `[e3] edit value="" actions=set_value,focus states=enabled`。
4. `act` —— 一次只做一个动作，`ref` 用 `@sXXXX:e3` 或裸 `e3`（只对当前快照有效）；默认 `refresh=true`
   会返回新 `snapshot` id 和 `diff: +a -r ~c` 及逐条变化。
5. 看 `diff` 判断是否生效；继续操作时用新快照里的 ref（旧 ref 一律 `REF_OUT_OF_SNAPSHOT`）。
   没变化且怀疑界面慢：`wait` 150–300ms 再 `snapshot`，不要连续盲点同一个 ref。
6. 需要留证/看像素时调 `capture`：`{"action":"screenshot"}`（可带 `path` 指定输出 PNG）→ 返回保存路径与尺寸；
   录屏窗口用 `{"action":"start"}` 开黄框、`{"action":"stop"}` 关。控件树能判断的状态优先读 `snapshot`/`diff`。
7. 断线 / 换了 MCP 进程：`session_resume`（不带参=最近会话；带 `session_id`=指定会话）→ 自动按
   `window_id`（找不到再按 app/title）重绑窗口并返回新快照与 refs。

### act 动作速查（语义优先，不用鼠标）

- `click`：优先 InvokePattern / SelectionItem / Toggle / ExpandCollapse；纯 Edit/Document 退 SetFocus；
  最后才 `post_click`（后台窗口消息，不移动光标）。`checkbox/radiobutton` 的 click 会走 toggle/select。
- `set_value text`：ValuePattern 整值替换；失败退 全选+键盘输入。`type text`：真实键盘（SendInput，
  **会把窗口提到前台**）在光标处插入；`press keys`（如 `["ctrl","s"]`）与 `key` 同理。
- `check / uncheck / toggle / select / expand / collapse / scroll / focus / wait(ms)`。
- `pointer_click x y`：**唯一的真实鼠标模式**——移动系统光标（默认 120ms ease-out 轨迹，`instant=true`
  直接跳）并点击，会打扰用户；控件树能做的动作一律不用它。
- 所有语义动作不移动鼠标；只有 `type/press/key` 需要前台键盘焦点，其余在后台完成。

## 5. 常见坑

- **UWP 应用冷启动**：`list_windows` 看到窗口后控件树可能还没长全（如计算器只有 8 个节点）。
  重试 `snapshot` 直到看到目标按钮（如 `button "七"`）再操作。
- **同名节点**：用 `role` + `name` 精确匹配；节点行里 `actions` 决定能不能点。
- **Edit 的 name** 可能为空（已去掉借来的相邻 Static 名），用 `role=edit` + `value` 识别。
- **UWP 的显示值** 在 `text` 节点的 `name` 里（如 `"显示为 15"`），不是 value 字段。
- **中文/Unicode 输入** 用 `set_value` 最稳；必须走键盘时才用 `type`。
- **ref 生命周期**：每次 `act`（默认 refresh）都会产生新快照，旧 ref 立即失效。
- **不要**对浏览器网页用 UIA 点；**不要**多个对话共用主桌面；**不要**在不该动用户桌面时用主桌面
  computer-use——换 vdesk。
- **不要**在 `PAUSED_BY_USER` / `CONTROL_DENIED` / `USER_CONTROL` 后立刻重试侵入动作（会被拒或再弹窗）；
  先看 `status` 的 `control:` / `consent:` 行，或问用户。

## 6. 关联资料

- 本仓库：`D:\ai projects\denn-computer-use`（`README.md`、`docs/design.md`、`tools/uia_sandbox.py` 组件靶场、
  `tools/uac_mcp_e2e.py` UAC 端到端脚本）。
- vdesk：`D:\ai projects\vdesk\skills\virtual-desktop\SKILL.md`；UAC 里对应 `skills/virtual-desktop/SKILL.md`。