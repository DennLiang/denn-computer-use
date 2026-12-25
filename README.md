# denn-computer-use

**Accessibility-tree-first computer use for AI agents — the eyes and hands, without the brain.**

`denn-computer-use` gives agents such as Claude Code, Codex, or any MCP-compatible host a
uniform **observe → act → verify** loop on Windows desktops. It reads the UI Automation
control tree first, falls back through a cost ladder only when needed, and exposes everything
through a zero-dependency Python library, CLI, and stdio MCP server.

> Package `denn_computer_use` · CLI `denn-cu` · MCP server `denn-cu mcp`

## Why denn?

- **No model inside.** It does not plan, call an LLM, or remember anything. `snapshot` returns a
  compact control tree with short refs; your agent decides what to do next; `act` executes one
  action by ref and returns a fresh snapshot plus a diff.
- **Semantic first, mouse-free by default.** If a control supports `Invoke`, `Value`,
  `SelectionItem`, `Toggle`, or `ExpandCollapse`, denn uses it without moving the real cursor or
  stealing focus. Real mouse/keyboard input is reserved for `pointer_click`, `type`, `press`, and
  `key`.
- **Refs are bound to snapshots.** A ref is only valid in the snapshot that produced it. Stale or
  ambiguous refs fail loudly with `REF_OUT_OF_SNAPSHOT`, `STALE_REF`, `NOT_FOUND`, or
  `AMBIGUOUS_TARGET` — denn never guesses coordinates.
- **Explicit fallback ladder.** `programmatic` → `semantic` (UIA control tree) → `window_message`
  → `vision` → `refuse`. See [docs/design.md](docs/design.md).
- **Human-safe by design.** A global pause hotkey and an Allow/Deny takeover dialog keep the
  person in control of their own desktop.
- **Visible but unobtrusive.** A read-only, click-through HUD in the top-right corner shows the
  active mode, action, result, and a session identity badge. It stays hidden until work starts,
  auto-hides after the result, and is excluded from screenshots/recordings.
- **Zero third-party dependencies.** Pure Python standard library (`ctypes`, `tkinter`, `zlib`).

## Features

- Windows UI Automation backend with batched cache traversal for lower latency.
- Semantic actions: `click`, `set_value`, `type`, `focus`, `toggle`, `check`, `uncheck`,
  `select`, `expand`, `collapse`, `scroll`, `wait`, `press`, `key`, `pointer_click`.
- Snapshot diffs after every action, plus session persistence and `session_resume` across MCP
  reconnects.
- Native input feedback: soft ripple rings at the pointer, keycap/typing pills, target-element
  highlights, a rainbow breathing screen-edge glow, and a yellow capture frame.
- Full-screen PNG capture with a pure-stdlib GDI encoder.
- Pause/resume across processes (`Ctrl+Alt+P` or `denn-cu pause` / `resume`) and consent before
  real mouse/keyboard takeover.
- Stdio MCP server exposing eight tools: `status`, `list_windows`, `snapshot`, `act`, `pause`,
  `resume`, `capture`, `session_resume`.

## Requirements

- Windows 10 (1809+) or Windows 11
- Python 3.9+

## Quick start

```powershell
git clone https://github.com/DennLiang/denn-computer-use.git
cd denn-computer-use
pip install -e .
```

Run the in-memory demo (never touches the desktop):

```powershell
python -X utf8 -m denn_computer_use demo
```

Preview the HUD and visual effects:

```powershell
python -X utf8 -m denn_computer_use hud-preview --seconds 3 --effects
```

Take a real snapshot of a window:

```powershell
python -X utf8 -m denn_computer_use snapshot --app "Notepad" --json
```

List visible windows and backends:

```powershell
python -X utf8 -m denn_computer_use windows
python -X utf8 -m denn_computer_use backends
```

Run the test suite:

```powershell
python -m unittest discover -s tests -v
```

Set `DENN_TEST_GUI=1` to include the Tk HUD integration tests on Windows.

## Use as an MCP server

Any MCP-compatible client can launch the stdio server:

```json
{
  "mcpServers": {
    "denn-computer-use": {
      "command": "python",
      "args": ["-X", "utf8", "-m", "denn_computer_use", "mcp"],
      "env": {
        "DENN_HUD": "1",
        "DENN_CONSENT": "1"
      }
    }
  }
}
```

Or, after installing the package, use `denn-cu mcp`.

Typical tool sequence:

1. `status` — read backend, capabilities, pause/consent state, hotkey.
2. `list_windows` — find the target `window_id`.
3. `snapshot` — get the control tree with short refs such as `e3` or `@s1a2b3c4d:e3`.
4. `act` — perform one semantic action; the result includes a new snapshot and diff.
5. `capture` — optionally take a screenshot (`{"action": "screenshot"}`) or toggle the
   recording frame (`start` / `stop`).
6. `session_resume` — rebind a saved session after reconnecting.

For an agent-oriented guide, see [skills/denn-computer-use/SKILL.md](skills/denn-computer-use/SKILL.md).

## Safety and human control

- **Pause anytime:** press `Ctrl+Alt+P` (falls back to `Ctrl+Alt+Shift+P`, `Ctrl+Alt+F9`, then
  `Ctrl+Shift+F10` if the hotkey is taken) or run `denn-cu pause`. While paused, every write
  action returns `PAUSED_BY_USER`; read-only tools and `wait` still work. Resume with the hotkey,
  `denn-cu resume`, or the MCP `resume` tool.
- **Takeover consent:** before real mouse/keyboard input (`type`, `press`, `key`,
  `pointer_click`, or keyboard fallback for `set_value`), a top-most dialog asks the person to
  Allow or Deny, with a 10-second auto-allow countdown. Touching the mouse/keyboard during the
  countdown keeps control with the person (`USER_CONTROL`). Denying returns `CONTROL_DENIED`.
- **Headless by default:** semantic actions do not move the cursor or raise windows. Only
  `pointer_click` moves the real cursor, and `type` / `press` / `key` require foreground focus.
- **Opt-out switches:** `DENN_CONSENT=0` disables the consent dialog (for tests/unattended
  automation); `DENN_HUD=0` hides the HUD.

## Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `DENN_HUD` | on for MCP | `0` disables the HUD entirely |
| `DENN_HUD_LINGER_MS` | `2500` | How long the panel stays after the last result |
| `DENN_HUD_ALPHA` | `0.66` | Panel background opacity (`0.35`–`0.95`) |
| `DENN_HUD_EXCLUDE` | `1` | Exclude HUD/effects from capture via `WDA_EXCLUDEFROMCAPTURE` |
| `DENN_HUD_EFFECTS` | `1` | Master effect switch; `DENN_HUD_RIPPLE/FRAME/KEYCAP/HIGHLIGHT/GLOW=0` disables one |
| `DENN_HUD_LABEL` / `DENN_HUD_ACCENT` | auto | Identity label / accent colour |
| `DENN_CAPTURE_DIR` | state dir `captures/` | Default output directory for `capture` screenshots |
| `DENN_CONSENT` | on for `uia`, off for `fake` | `0` auto-allows (tests/E2E), `1` forces the dialog |
| `DENN_CONSENT_COUNTDOWN` | `10` | Consent countdown in seconds; `0` allows without asking |
| `DENN_CONSENT_IDLE` | `10` | Idle seconds required before asking again after a denial |
| `DENN_PAUSE_HOTKEY` | fallback chain | Explicit pause hotkey, e.g. `ctrl+alt+p` |
| `DENN_STATE_DIR` | `~/.denn-computer-use` | Shared state: `control.json`, `sessions/`, `captures/` |

## CLI reference

| Command | Purpose |
| --- | --- |
| `denn-cu demo [--hud] [--json]` | Scripted in-memory demo of snapshot/act/diff |
| `denn-cu windows [--json]` | List visible top-level windows |
| `denn-cu snapshot --app NAME [--json]` | Take a UIA snapshot of a window |
| `denn-cu backends` | Show available backends |
| `denn-cu mcp [--backend fake\|uia] [--no-hud]` | Run the stdio MCP server |
| `denn-cu hud-preview [--seconds N] [--effects]` | Preview HUD and visual effects |
| `denn-cu screenshot [--out PATH] [--json]` | Capture the screen to PNG |
| `denn-cu pause [--reason TEXT] [--seconds N]` | Pause desktop control |
| `denn-cu resume` | Resume desktop control |

## Project structure

```text
denn_computer_use/
  errors.py          unified error codes (DennError)
  models.py          Node / Snapshot / Ref / Action / ActResult / SnapshotDiff
  session.py         Session: snapshot / act / ref checks / diffs / HUD events / pause guards
  session_store.py   atomic JSON session persistence (up to 20 sessions)
  control.py         shared pause flag control.json
  consent.py         takeover consent logic (dialog / auto / idle detection)
  consent_dialog.py  standalone Tk Allow/Deny dialog subprocess
  hotkey.py          global pause hotkey listener with fallback chords
  mcp_server.py      stdio MCP server (8 tools)
  ladder.py          capability ladder and routing policy
  hud.py             top-right HUD, glow, ripple, keycap, highlight, capture frame
  capture.py         pure-stdlib GDI screen capture to PNG
  cli.py             denn-cu CLI
  backends/
    base.py          Backend interface
    fake.py          in-memory demo backend (Demo Notes)
    uia.py           Windows UI Automation backend (cached traversal)
    _win32.py        Win32 helper: real click, eased pointer, keyboard, observers
tools/
  uia_sandbox.py     Win32 component sandbox for integration tests
  mcp_e2e.py         end-to-end stdio MCP smoke test (sandbox + Calculator + capture + HUD)
tests/               unittest suite
docs/
  design.md          object model, protocol, error codes, ladder, backend notes
  references.md      related projects and design credits
```

## Documentation

- [docs/design.md](docs/design.md) — architecture and protocol details
- [docs/references.md](docs/references.md) — prior art and design credits
- [skills/denn-computer-use/SKILL.md](skills/denn-computer-use/SKILL.md) — agent usage guide

## Status

M1.3 is implemented: UIA backend with cached traversal, Win32 input helper, `session_resume`,
HUD with effects, pure-stdlib capture, stdio MCP server with 8 tools, CLI, pause/resume hotkey,
and takeover consent dialog. Planned next: CDP/DOM backend, batch actions, safety policies, and
optional vision fallback. See [docs/design.md](docs/design.md) for the milestone details.

## Contributing

Contributions are welcome — bug reports, backend implementations, tests, and documentation.
Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## License

[MIT](LICENSE)