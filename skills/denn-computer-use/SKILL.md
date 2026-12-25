---
name: denn-computer-use
description: Use when you need to operate native Windows application UI on the current desktop (click buttons, fill forms, toggle checkboxes, pick dropdown items, read control trees / UI state). Exposes the UAC default MCP "denn-computer-use" tools (status / list_windows / snapshot / act / pause / resume / capture / session_resume) with an accessibility-tree-first approach (UI Automation semantic actions without moving the mouse or stealing focus); capture handles full-screen screenshots / recording state and the yellow capture border; pause/resume lets the AI or the user pause or resume control; before taking over the real mouse/keyboard the AI shows an Allow/Deny confirmation dialog (auto-allow after 10s, denial returns CONTROL_DENIED). This skill also defines: when to use main-desktop computer use vs. an isolated virtual desktop; parallel-conversation and conflict conventions; handling pause and takeover-confirmation return codes; capability declarations and the fallback ladder; the standard snapshot -> act -> diff loop and session_resume reconnection.
---

# denn-computer-use: accessibility-tree-first desktop guide (for agents)

`denn-computer-use` is a stdio MCP server. Tool names depend on your host's namespace, e.g.
`mcp__denn-computer-use__{status,list_windows,snapshot,act,pause,resume,capture,session_resume}`.
It only does "read the control tree + semantic actions + verification"; **there is no model
and no planning inside** — the planning loop lives in the calling agent.

## 1. Choose a route first

Use the highest-priority route that can accomplish the task:

| Priority | Situation | Use |
|---|---|---|
| 1 | Anything doable via CLI / API / deep link / files | Programmatic access (Bash/PowerShell/HTTP); **do not touch the UI** |
| 2 | Content inside a web page or Electron/WebView | Browser tools / CDP DOM/AX (more accurate than UIA); e.g. a CDP or embedded browser tool |
| 3 | A native Windows app already open on the user's main desktop (Win32 / UWP / WPF / Qt / WinUI), single conversation, user is idle or tolerant of UI changes | **`denn-computer-use` (main desktop, UIA control tree)** |
| 4 | Multiple conversations at once / do not interrupt the user / focus, dialogs, or full-screen apps are a problem / need a clean logged-out instance | **An isolated virtual desktop** (if your host provides one, e.g. vdesk with `uia-*`/`uia2-*` channels) |
| 5 | No control tree and no semantic action works | Confirm with a read-only snapshot, then tell the user honestly; do not guess coordinates and click blindly |

**Main desktop vs. isolated desktop rule of thumb**:
- "Operate a window the user already has open, read/change its current content" -> main desktop
  `denn-computer-use`.
- "Parallel, isolated, do not touch the user's desktop, need exclusive control" -> an isolated
  virtual desktop (one host = one desktop + one port).
- For web pages, never prefer UIA; use CDP/browser tools first.

## 2. Parallelism and conflict conventions (equivalent to a "singleton")

- Current state: **there is no cross-process singleton lock**. One MCP process = one Session
  (`session_id`, its own HUD, its own snapshot history).
- On one physical desktop, **only one conversation should drive at a time**: two conversations
  operating the main desktop simultaneously fight over focus and mutate each other's UI, and
  each other's refs become stale (`REF_OUT_OF_SNAPSHOT` / `STALE_REF`).
- To run multiple conversations **in parallel**, give each conversation its own isolated virtual
  desktop and work there; the main desktop stays single-occupancy.
- Before operating the main desktop, check yourself: use `list_windows` to see whether the
  target window is in use by the person; if the person is moving the mouse/keyboard or the
  window is changing, take a read-only `snapshot` first or switch to an isolated desktop.
- HUD: each MCP process shows a read-only translucent panel in the top-right corner (black
  background alpha≈0.66, session identity badge/accent colour, current mode/action/result,
  rainbow edge glow while driving); **no startup popup, auto-hides when idle** (about 2.5s
  after the last result, configurable via `DENN_HUD_LINGER_MS`). Multiple instances show
  separate HUDs, which is one more reason to use isolated desktops for parallel work. HUD and
  effect windows use `WDA_EXCLUDEFROMCAPTURE` so they never appear in screenshots/recordings.
- Input visualization (automatic, no tool call needed): only real mouse/keyboard input
  (`pointer_click`, `type` keyboard fallback, `press`/`key`) paints soft ripples at the pointer
  (click cyan `#38bdf8` / keys amber `#fbbf24`, ~380ms) and shows a keycap pill
  (e.g. `Ctrl + S`) / typing pill; UIA semantic actions never move the mouse or paint ripples,
  and instead show a fading highlight frame on the target element. Use the `capture` tool for
  screenshots/recording: `action="screenshot"` flashes a yellow frame (solid outer, fading
  inner, 16px) and saves a PNG returning its path; `action="start"` / `"stop"` toggles the
  persistent yellow frame during recording.

## 2.1 Human conflict: pause / resume and takeover consent (must read)

**The user can stop you at any time** — `Ctrl+Alt+P` (falls back automatically to
`Ctrl+Alt+Shift+P` if taken; see the `hotkey:` line in `status`) or `denn-cu pause|resume`.
The pause state is stored in the shared file `control.json` and **shared by all MCP processes**;
the HUD persistently shows `● Paused · AI idle`.

- On `PAUSED_BY_USER`: **stop immediately, do not retry and do not work around it with another
  action** (read-only tools and `act kind=wait` still work). Tell the user "paused; waiting for
  you to continue"; resume after the user resumes (hotkey / `resume`). While paused you can
  still call `status` to see `control: paused (...)`. Do not spam polling — check `status`
  every few seconds or wait for a user message.
- The AI may also call `pause(reason?, seconds?)` to yield the desktop on purpose (e.g. ask the
  user to enter a captcha or close a dialog), auto-resuming after the timeout, or call
  `resume()` later. Do not use it as an automatic fallback for failed actions.
- **Takeover consent**: the first real mouse/keyboard action (`type` / `press` / `key` /
  `pointer_click`, and `set_value` when it falls back to keyboard typing) shows a topmost
  dialog "AI requests control of mouse / keyboard" with Allow / Deny buttons and a **10-second
  auto-allow countdown**:
  - If the person moves the mouse/keyboard during the countdown without choosing ->
    `USER_CONTROL`; clicking Deny -> `CONTROL_DENIED`.
  - After Allow you enter a **control period**: further invasive actions do not re-prompt until
    the person touches the mouse/keyboard (taking the desktop back), or a pause/resume.
  - `CONTROL_DENIED`: the user explicitly refused — **do not retry the same invasive action**;
    switch to pure semantic actions (click/set_value/toggle… that do not touch the mouse), or
    stop and ask the user.
  - `USER_CONTROL`: the person is using the desktop — yield control, do not retry immediately;
    wait until they are idle for ~10s, or ask the user, or switch to an isolated desktop.
  - `CONTROL_UNAVAILABLE`: the dialog could not be shown (e.g. non-interactive desktop) — do
    not force it; use semantic actions or an isolated desktop.
  - To avoid the dialog: prefer semantic actions; `type/press/key/pointer_click` are last
    resorts. `act kind=wait` never prompts.
- `status` includes three extra lines: `control: active | paused (...)`,
  `consent: off (auto-allow...) | dialog (countdown=10, idle_after_deny=10, granted=yes|no)`,
  `hotkey: ...` (`not started` when the listener is off).

## 3. Where capabilities are declared (machine-readable + human-readable)

- **Machine-readable**: call `status` first and read the `capabilities:` line (backend,
  selectors, available actions/patterns, unsupported items) and `session:`.
  Current UIA backend:
  `actions=click,set_value,type,focus,toggle,check,uncheck,select,expand,collapse,scroll,wait,press,key,pointer_click`;
  `patterns=invoke,selectionitem,toggle,expandcollapse,value,scroll,scrollitem,text`;
  `no_vision=true; no_cdp=true`; `capture=screenshot,start,stop`.
- **Human-readable**: this SKILL.md.
- Node-level capabilities: every node returned by `snapshot` carries
  `actions=... states=...`; an action not listed for that node returns `NOT_SUPPORTED`, so
  change the action or the route instead of clicking coordinates manually.

## 4. Standard operating loop (follow this order)

1. `status` — confirm backend=uia, hud, session_id, capabilities, plus `control:` (paused? by
   whom), `consent:` (dialog on/off, whether a control period is already granted), `hotkey:`
   (active pause chord). If `control:` says paused, do not act yet.
2. `list_windows` (optional `app` substring) — get `window_id` (`w:<hex>`), app, title, pid,
   bounds.
3. `snapshot` — pick `window_id` (or `app`); node limit defaults to 160 (5–600). For large
   windows use `interactive_only=true` or `skeleton=true`; the first line is
   `snapshot sXXXX ... nodes=N complete=true`, followed by one node per line:
   `[e3] edit value="" actions=set_value,focus states=enabled`.
4. `act` — one action at a time; `ref` is `@sXXXX:e3` or bare `e3` (valid only for the current
   snapshot); default `refresh=true` returns a new `snapshot` id and `diff: +a -r ~c` with
   per-item changes.
5. Read `diff` to confirm the effect; continue with refs from the new snapshot (old refs always
   return `REF_OUT_OF_SNAPSHOT`). If nothing changed and the UI may be slow: `wait` 150–300ms
   then `snapshot`; do not blindly click the same ref repeatedly.
6. Use `capture` when evidence/pixels are needed: `{"action":"screenshot"}` (optional `path`
   for the PNG) -> saved path and dimensions; for recording use `{"action":"start"}` to show
   the yellow frame and `{"action":"stop"}` to hide it. Prefer `snapshot`/`diff` whenever the
   control tree can tell the state.
7. After a disconnect or a new MCP process: `session_resume` (no args = most recent session;
   `session_id` = specific session) -> rebinds the window by `window_id` (fallback app/title)
   and returns a fresh snapshot and refs.

### Action cheatsheet (semantic first, mouse-free)

- `click`: prefer InvokePattern / SelectionItem / Toggle / ExpandCollapse; plain Edit/Document
  falls back to SetFocus; last resort is `post_click` (background window message, no cursor
  movement). `click` on `checkbox/radiobutton` uses toggle/select.
- `set_value text`: ValuePattern whole-value replacement; falls back to select-all + keyboard
  typing on failure. `type text`: real keyboard (SendInput, **brings the window to foreground**)
  inserts at the caret; `press keys` (e.g. `["ctrl","s"]`) and `key` behave similarly.
- `check / uncheck / toggle / select / expand / collapse / scroll / focus / wait(ms)`.
- `pointer_click x y`: **the only real-mouse mode** — moves the system cursor (default 120ms
  ease-out path, `instant=true` jumps) and clicks, disturbing the user; never use it when the
  control tree can do the action.
- All semantic actions never move the mouse; only `type/press/key` need foreground keyboard
  focus, the rest work in the background.

## 5. Common pitfalls

- **UWP cold start**: after `list_windows` sees a window, its control tree may still be
  incomplete (e.g. Calculator shows only 8 nodes). Retry `snapshot` until the target button
  appears (e.g. `button "Seven"`, or the localized equivalent) before acting.
- **Duplicate names**: match by `role` + exact `name`; the `actions` on the node line determine
  whether it can be clicked.
- **Edit `name`** may be empty (borrowed adjacent Static names are stripped); identify by
  `role=edit` + `value`.
- **UWP display values** live in the `text` node's `name` (e.g. `"Display is 15"`), not in a
  value field.
- **Unicode/non-ASCII input**: `set_value` is the most reliable; use `type` only when keyboard
  input is required.
- **Ref lifetime**: every `act` (with default refresh) produces a new snapshot, so old refs
  expire immediately.
- **Do not** click web pages with UIA; **do not** share the main desktop across multiple
  conversations; **do not** use main-desktop computer use when the user's desktop should not be
  touched — use an isolated desktop instead.
- **Do not** immediately retry an invasive action after `PAUSED_BY_USER` / `CONTROL_DENIED` /
  `USER_CONTROL` (it will be refused or prompt again); check the `control:` / `consent:` lines
  in `status`, or ask the user.

## 6. Related resources

- This repository: `README.md`, `docs/design.md`, `tools/uia_sandbox.py` (component sandbox),
  `tools/mcp_e2e.py` (end-to-end smoke test).
- Host-provided virtual desktop skill/documentation, if you have one.