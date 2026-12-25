# Related projects and design credits

Researched on 2026-12-24. We borrow design ideas only and do not copy code.
Each project's license is noted below.

## 1. vercel-labs/agent-desktop (primary reference)

- Repository: https://github.com/vercel-labs/agent-desktop (Apache-2.0, ~29.5k stars)
- What it is: CLI + C library + MCP, **no model**; reads the OS accessibility tree and returns
  JSON with a snapshot-scoped ref on every actionable element.
- Usage: `agent-desktop snapshot --app Finder -i` → `agent-desktop click '@s8f3k2p9:e8'` →
  snapshot again to verify.
- Ideas borrowed:
  - Snapshot-scoped refs (`@<sid>:<ref>`); stale refs report `STALE_REF`, ambiguous windows
    report `AMBIGUOUS_TARGET`;
  - Headless by default (no cursor movement, no focus stealing); `--headed` enables physical
    input;
  - For dense apps, start with `--skeleton` then drill down with `--root`;
  - Prefer semantic actions when state can be verified (`check/uncheck` over `toggle/click`).
- Platforms: macOS AX / Windows UI Automation (Win10 1809+) / Linux AT-SPI.
- Limitations: apps without an accessibility tree are invisible; canvas/custom-drawn controls
  are weaker than screenshot-based tools; Windows binary is unsigned.

## 2. microsoft/Hybrid-Computer-Use (HCU)

- Repository: https://github.com/microsoft/Hybrid-Computer-Use (MIT);
  project page: https://microsoft.github.io/Hybrid-Computer-Use/
- Paper: arXiv:2610.41432
- What it is: MCP server with two tools, `AX` + `GUI`, alongside the agent's own shell/file
  tools; three channels (code / AX / GUI).
- Ideas borrowed:
  - Compact AX working tree with short refs (`aN → wN → rN`);
  - **Batch actions (≤64) + in-call waits + AX diff in the response**;
  - **Target guard** (re-resolve refs against the live tree / owning window before input) and
    **layout guard** (window moved/closed/occluded after screenshot -> send no input, return a
    new screenshot);
  - Data (vs. CUA Driver, same model and harness): OSWorld 1.0 steps −38.6%, time −40.7%,
    tokens −67%, cost −59.1%; Windows Agent Arena 80.86% (+8.97pp), time −36%, cost −50.6%;
  - A 1080p screenshot loop costs ~2.4K tokens per turn and breaks prompt caching; the text
    tree is cheaper.
- Notes: research release (build from source; Windows requires .NET 8); the authors warn that
  real input is dangerous for untrusted tasks — use an isolated desktop / disposable VM.

## 3. deskref (agent-desktop fork with unified CDP refs)

- Package: https://www.npmjs.com/package/deskref
- Idea borrowed: **one ref loop for both native apps and Chrome** (`snapshot --surface web` uses
  Chrome DevTools); Mac dev suite 186s vs. 439s upstream (~2.4×); web task wall time −64% on
  Mac / −88% on Linux.
- Conclusion: CDP is not the slow tier; it belongs to the same semantic tier as UIA.

## 4. garv-seth/tachyhand (local voice + control tree)

- Repository: https://github.com/garv-seth/tachyhand (Apache-2.0)
- Ideas borrowed:
  - Walk the AX tree once, then maintain it incrementally through accessibility notifications;
  - Decision ladder: explicit steps → deep links → mental math → planner → precise labels →
    screen text → **single-token 4B choice**;
  - Use vision only when no label exists (9B model + numbered boxes);
  - Guards: do not click within 2 seconds of human input; refuse if occluded or pixels changed;
    verify results by re-observing.
- Data: 78ms click decision, 185ms speech-to-keypress (Mac mini, real-time voice stream).

## 5. Why denn exists (background)

- OpenAI Skydive (2026-12-14): live screen video stream + voice token stream into one model,
  17×/26× response speed, full OSWorld 2.1 task ~5× (11 min → 2 min); closed source, subscription.
- Freefall (MIT open-source alternative): change-gated frame capture + line-oriented command
  stream + Instant + Decider + speculative early stop; exposes a "thin native client + Python
  Brain" protocol (`ws://127.0.0.1:8765/v1/session`).
- Conclusion: denn focuses only on the eyes-and-hands protocol layer, packaging
  "control-tree first + ladder fallback + snapshot-bound refs + HUD" as a reusable base.

## 6. Other Windows UIA references

- bun-uia (npm; Windows UIA library + MCP)
- Windows-MCP / Terminator / winhands / ahk-mcp
- a11y-computer-use (PyPI; AX-first + CDP; partial Windows support)

## 7. Related local tools

- vdesk: virtual desktop host with UIA/UIA2 and CDP channels; denn can run in the current
  desktop or inside a hidden vdesk desktop.
- universal_ai_console (UAC): planner / UI entry point that invokes denn via CLI or MCP.

## 8. HUD / input visualization references (updated 2026-12-24)

Used to decide "when to show, what to show, and what not to show":

- **@agent-sh/computer-use-linux indicator**
  (https://www.npmjs.com/package/@agent-sh/computer-use-linux): click-through overlay; a
  software cursor slides to the target with a ripple for pointer actions only, while AT-SPI
  semantic actions (`perform_action` / `set_value`) update a status pill without moving the
  cursor; `press_key` shows a keycap, `type_text` shows a typing line; screen-edge glow;
  the overlay does not draw during screenshots so the agent never sees itself.
- **vercel-labs/agent-desktop cursor-overlay**
  (https://agent-browser.dev/desktop/commands/system): agent cursor + click ripple + element
  highlight; draws a caret at the insertion point after type/set-value.
- **niri-computer-use** (https://ayagmar.github.io/niri-computer-use/start/noctalia-plugin/):
  small robot and caption beside agent actions; soft screen-edge glow while driving, invisible
  while idle.
- **Screen Studio** (https://screen.studio/): automatic zoom on clicks + smooth cursor paths +
  keyboard shortcut overlay.
- **Carnac** (http://carnac.gh.miniasp.com/), **PointerFocus**
  (https://mail.pointerfocus.com/), **Mouseposé** (https://preview.boinx.com/mousepose/):
  click ripples (configurable colour/diameter/duration), keyboard visualization, cursor
  spotlight — pure presentation layers, click-through, never steal focus.
- **Windows 11 Windows.Graphics.Capture yellow border**
  (https://techyorker.com/windows-11-screenshot-privacy-control-screen-capture-and-recording/):
  the OS draws a yellow notification border whenever the screen/window is being captured — the
  "full-screen yellow frame during screenshots/recording" follows this familiar signal.

## 9. Human-conflict control / takeover consent (updated 2026-12-24)

Reference: `windows-mcp` 0.9.x (an early computer-use MCP server):

- `src/windows_mcp/desktop/control_consent.py`: **subprocess dialog**
  (`python -I control_consent.py <seconds>` + topmost Tk window, buttons "Allow now / Deny",
  closing the window means deny, countdown `consent_countdown_seconds` default 10s; exit codes
  10 allow / 11 deny / 12 timeout; parent kills on `subprocess` timeout). A separate process
  keeps Tk from blocking the MCP main loop and works well with `-I` isolation.
- `src/windows_mcp/desktop/control.py`: control state machine `ControlState(ready/ai/user)` +
  business codes `USER_CONTROL / TAKEOVER_PENDING / CONTROL_DENIED / CONTROL_UNAVAILABLE`;
  `begin_call()` checks `GetLastInputInfo` before each call to see whether the user is still
  using the mouse/keyboard; once granted, control lasts until physical user input takes the
  desktop back (`_last_physical_event` later than the last injected input) or until a denial
  cools down for `idle_timeout_seconds` (default 10s); `_CONSENT_GRACE_SECONDS = 1.0` (the
  click on "Allow" itself does not count as taking control back).
- Simplified version in denn (design §16): only `pause` / `resume` MCP tools + `Ctrl+Alt+P`
  hotkey + shared `control.json` pause state + a consent dialog before invasive actions
  (`type`/`press`/`key`/`pointer_click`, and keyboard fallback of `set_value`); no low-level
  input hooks or global state machine.