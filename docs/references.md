# 参考项目与借鉴条款

调研时间：2026-12-24。只借设计，不复制代码（各项目许可证见下）。

## 1. vercel-labs/agent-desktop（首选参考）

- 仓库：https://github.com/vercel-labs/agent-desktop （Apache-2.0，约 29.5k star）
- 定位：CLI + C 库 + MCP，**没有模型**；读 OS 无障碍树返回 JSON，每个可操作元素带 snapshot 级 ref。
- 用法：`agent-desktop snapshot --app Finder -i` → `agent-desktop click '@s8f3k2p9:e8'` → 再 snapshot 验证。
- 借鉴：
  - snapshot 级 ref（`@<sid>:<ref>`）；过期报 `STALE_REF` / 多窗口歧义报 `AMBIGUOUS_TARGET`；
  - 默认 headless（不挪光标、不抢焦点），`--headed` 才用物理输入；
  - 密集应用先 `--skeleton` 再 `--root` 钻取；
  - 语义动作可验证状态时优先（`check/uncheck` 优于 `toggle/click`）。
- 平台：macOS AX / Windows UI Automation（Win10 1809+）/ Linux AT-SPI。
- 局限：无无障碍树的应用看不了；画布/自绘控件不如截图派；Windows 二进制未签名。

## 2. microsoft/Hybrid-Computer-Use（HCU）

- 仓库：https://github.com/microsoft/Hybrid-Computer-Use （MIT）；项目页：https://microsoft.github.io/Hybrid-Computer-Use/
- 论文：arXiv:2610.41432
- 定位：MCP server，两个工具 `AX` + `GUI`，与 agent 自带 shell/文件工具并列；三通道（代码 / AX / GUI）。
- 借鉴：
  - 精简 AX 工作树 + 短 ref（`aN → wN → rN`）；
  - **批量动作（≤64）+ 调用内等待 + 返回 AX diff**；
  - **target guard**（输入前对照 live tree / 所属窗口重解析 ref）与 **layout guard**
    （截图后窗口移动/关闭/被遮挡 → 不发任何输入，返回新截图）；
  - 数据（相对 CUA Driver，同模型同框架）：OSWorld 1.0 步数 −38.6%、时间 −40.7%、
    token −67%、成本 −59.1%；Windows Agent Arena 80.86%（+8.97pp）、时间 −36%、成本 −50.6%；
  - 截图循环每轮 1080p ≈ 2.4K token 且破坏 prompt cache；文本树更省。
- 注意：研究发布（build from source，Windows 需 .NET 8）；官方提醒发真实输入，不可信任务用独立桌面/一次性 VM。

## 3. deskref（agent-desktop fork，CDP 统一 ref）

- 包：https://www.npmjs.com/package/deskref
- 借鉴：**同一套 ref 循环统一 native + Chrome**（`snapshot --surface web` 走 Chrome DevTools），
  Mac 开发集 186s vs 上游 439s（约 2.4×）；网页任务 wall time Mac −64% / Linux −88%。
- 结论：CDP 不是慢层，和 UIA 同属 semantic 档。

## 4. garv-seth/tachyhand（本地语音 + 控件树）

- 仓库：https://github.com/garv-seth/tachyhand （Apache-2.0）
- 借鉴：
  - 走一次 AX 树，之后靠 accessibility 通知增量维护；
  - 决策阶梯：明确步骤 → 深链 → 口算 → planner → 精确标签 → 屏幕文本 → **单 token 4B 选择**；
  - 只有无标签时才用视觉（9B + numbered boxes）；
  - guard：人动键鼠 2 秒内不点；被遮挡 / 像素变了拒点；结果靠重新观察验证。
- 数据：点击决策 78ms、说完到按键 185ms（Mac mini，语音实时流）。

## 5. 为什么做 denn（背景）

- OpenAI Skydive（2026-12-14）：live 屏幕视频流 + 语音 token 流进同一模型，响应 17×/26×，
  整任务 OSWorld 2.1 约 5×（11 分钟 → 2 分钟）；闭源、订阅制。
- Freefall（MIT 开源替代）：变化门控截帧 + 逐行命令流 + Instant + Decider + 投机早停；
  暴露了「原生薄客户端 + Python Brain」的协议（`ws://127.0.0.1:8765/v1/session`）。
- 结论：我们做 denn —— 只做眼睛和手的协议层，把「控件树优先 + 阶梯退化 + ref 绑定 + HUD」
  固化成可复用的 private 底座。

## 6. 其他 Windows UIA 参考

- bun-uia（npm，Windows UIA 库 + MCP）
- Windows-MCP / Terminator / winhands / ahk-mcp
- a11y-computer-use（PyPI；AX 优先 + CDP；Windows 部分支持）

## 7. 本项目内部依赖

- vdesk：`D:\ai projects\vdesk`（隐藏桌面宿主 + `vdesk_uia2.py` 纯 ctypes IUIAutomation 通道 + CDP 会话）。
- universal_ai_console：`D:\ai projects\universal_ai_console`（规划器 / UI 入口）。
## 8. HUD / 输入可视化参考（2026-12-24 补充）

用来设计「何时显示、显示什么、哪些不显示」：

- **@agent-sh/computer-use-linux indicator**（https://www.npmjs.com/package/@agent-sh/computer-use-linux）：
  点击穿透 overlay；软件光标只在 pointer 动作滑向目标并 ripple，AT-SPI 语义动作（perform_action /
  set_value）只在状态 pill 提示、不移动光标；press_key 显示 keycap、type_text 显示 typing line；
  整屏边缘 glow；截图时 overlay 不绘制，避免 agent 看到自己。
- **vercel-labs/agent-desktop cursor-overlay**（https://agent-browser.dev/desktop/commands/system）：
  agent cursor + click ripple + element highlight；type/set-value 后在插入点画 caret。
- **niri-computer-use**（https://ayagmar.github.io/niri-computer-use/start/noctalia-plugin/）：
  代理动作旁边的小机器人与 caption；驱动期间屏幕边缘柔光（glow），空闲不可见。
- **Screen Studio**（https://screen.studio/）：点击自动放大 + 平滑光标轨迹 + 键盘快捷键 overlay。
- **Carnac**（http://carnac.gh.miniasp.com/）、**PointerFocus**（https://mail.pointerfocus.com/）、
  **Mouseposé**（https://preview.boinx.com/mousepose/）：点击扩散环（可配颜色/直径/时长）、
  键盘可视化、光标聚光灯——纯展示层，点击穿透、不抢焦点。
- **Windows 11 Windows.Graphics.Capture 黄色边框**（https://techyorker.com/windows-11-screenshot-privacy-control-screen-capture-and-recording/）：
  系统在屏幕/窗口被捕获时自动画黄色通知边框——「录屏/截图时整屏黄框」就是沿用这个用户已熟悉的信号。

## 9. 人机冲突控制 / 接管确认（2026-12-24 补充）

参考 `D:\ai projects\other_vdesks\windows-mcp`（0.9.x 版，UAC 早期的 computer-use MCP）：

- `src/windows_mcp/desktop/control_consent.py`：**子进程弹窗**（`python -I control_consent.py <秒>` +
  topmost Tk 窗，按钮「Allow now / Deny」，关窗=拒绝，倒计时 `consent_countdown_seconds` 默认 10s；
  退出码 10 allow / 11 deny / 12 timeout；主进程 `subprocess` 超时 kill）。独立进程避免 Tk 线程卡住
  MCP 主循环，也方便 `-I` 隔离运行。
- `src/windows_mcp/desktop/control.py`：控制状态机 `ControlState(ready/ai/user)` +
  `USER_CONTROL / TAKEOVER_PENDING / CONTROL_DENIED / CONTROL_UNAVAILABLE` 业务码；
  `begin_call()` 在每次调用前用 `GetLastInputInfo` 判断用户是否还在动键鼠；
  同意后控制期有效直到用户物理输入收回桌面（`_last_physical_event` 晚于最后注入输入）、
  被拒后等用户空闲 `idle_timeout_seconds`（默认 10s）才再问；`_CONSENT_GRACE_SECONDS = 1.0`
  （点「Allow」那一下点击不算收回桌面）。
- 借鉴到 denn 的裁剪版（design §16）：只有 pause/resume 两个 AI 工具 + `Ctrl+Alt+P` 热键 +
  `control.json` 共享暂停态 + 侵入动作（type/press/key/pointer_click，及 set_value 的键盘退化）
  前弹窗；不引入低电平输入钩子和全局状态机。
