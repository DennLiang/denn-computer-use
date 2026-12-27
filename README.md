# denn-computer-use

<!-- mcp-name: io.github.DennLiang/denn-computer-use -->

[![tests](https://github.com/DennLiang/denn-computer-use/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/DennLiang/denn-computer-use/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/denn-computer-use.svg)](https://pypi.org/project/denn-computer-use/)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![python: 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)
[![platform: Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D4.svg)](#requirements)
[![DennLiang/denn-computer-use MCP server](https://glama.ai/mcp/servers/DennLiang/denn-computer-use/badges/score.svg)](https://glama.ai/mcp/servers/DennLiang/denn-computer-use)

**Accessibility-tree-first computer use for AI agents — sub-second eyes and hands, no model inside.**

`denn-computer-use` gives Claude Code, Codex, or any MCP-compatible agent a uniform
**observe → act → verify** loop on Windows desktops. Instead of screenshotting pixels and guessing
coordinates, it reads the UI Automation control tree, executes one semantic action by snapshot-scoped
ref, and returns a fresh tree plus a diff in the **same call**.

<p align="center">
  <img src="docs/assets/demo.gif" alt="denn-computer-use driving a Win32 task board through the real stdio MCP server" width="880">
</p>

<p align="center">
  <a href="docs/assets/demo.mp4"><b>▶ Watch the full 26-second demo (MP4, 1.2 MB)</b></a>
  &nbsp;·&nbsp;
  <a href="docs/assets/demo-poster.png">poster</a>
  &nbsp;·&nbsp;
  <a href="#reproduce-the-demo">reproduce the recording</a>
</p>

> The clip above is a real recording: a stdio MCP client drives the bundled WPF task board
> (`tools/demo_app.ps1`) over the real UIA backend. The top-right panel is the live HUD; no mouse
> cursor moves. Captions and the intro/outro cards are added afterwards by `tools/render_demo.py`.

## Why denn?

- **It is fast because it never looks at pixels.** One `snapshot` returns a compact text tree
  (typically 20–50 lines) with short refs like `e3` or `@s1a2b3c4d:e3`. No screenshot upload, no
  vision inference, no coordinate guessing, no cursor travel.
- **Semantic actions are headless.** If a control supports `Invoke`, `Value`, `SelectionItem`,
  `Toggle`, or `ExpandCollapse`, denn calls the pattern directly — no cursor movement, no focus
  steal, no waiting for animations. Real mouse/keyboard input is reserved for `pointer_click`,
  `type`, `press`, and `key`.
- **Act and verify in one round trip.** Every `act` executes the requested action, takes a fresh
  snapshot, and returns only the diff. The agent sees what changed immediately instead of spending
  another turn asking "did that work?".
- **Refs are bound to snapshots.** A ref is valid only in the snapshot that produced it; stale or
  ambiguous refs fail loudly (`REF_OUT_OF_SNAPSHOT`, `STALE_REF`, `NOT_FOUND`,
  `AMBIGUOUS_TARGET`). Fewer silent misclicks means fewer expensive retry loops.
- **Human-safe by design.** A global pause hotkey, a click-through HUD, and an Allow/Deny takeover
  dialog keep the person in control of their own desktop.
- **Zero third-party dependencies.** Pure Python standard library (`ctypes`, `tkinter`, `zlib`).
  No browser driver, OCR engine, or ML runtime to install.

## Speed

Local benchmark on the bundled 23-node Win32 sandbox (`tools/benchmark.py`, 25 iterations, 80 ms
settle, HUD off, Windows 11, Python 3.9). Both actions include a **fresh snapshot + diff**.
Absolute numbers depend on background CPU load; across repeated local runs the medians ranged from
about 70–180 ms for `snapshot` and 220–420 ms for `act + verify`. One conservative run:

| Operation | Median | Mean | p95 | Notes |
| --- | ---: | ---: | ---: | --- |
| `snapshot` | **180.7 ms** | 175.4 ms | 300.3 ms | batched UIA cache traversal |
| `act set_value` + verify | **336.7 ms** | 345.2 ms | 516.6 ms | `ValuePattern`, no keyboard |
| `act click` (Invoke) + verify | **417.2 ms** | 428.8 ms | 634.4 ms | `InvokePattern`, no mouse |

A quieter run on the same machine returned **69.4 ms** snapshot, **223.8 ms** `set_value` + verify,
and **271.6 ms** `Invoke` click + verify. With the HUD on and screen recording active, full MCP
round trips in the demo still land around 0.5–1.0 s including all capture overhead. Run the
benchmark yourself:

```powershell
python -X utf8 tools/benchmark.py --iterations 25
```

### How that compares with a screenshot-first loop

| | Typical screenshot-first desktop agent | denn-computer-use |
| --- | --- | --- |
| Observation | PNG screenshot parsed by a vision model | compact UIA text tree with short refs |
| Per-step turns | screenshot → reason → coordinates → input → screenshot | `act` returns action result + fresh snapshot + diff |
| Local latency | vision inference + image upload + input + capture | ~0.2 s snapshot, ~0.35 s semantic act + verify |
| Input side effects | moves the real cursor and steals focus | semantic patterns leave cursor/focus alone |
| Failure mode | slight pixel drift or missed click | explicit stale/ambiguous ref error |
| Token cost | image tokens every step | a few dozen lines of text |
| Requirements | vision model / OCR stack | Python 3.9+ on Windows |

This is not a model benchmark: denn contains **no model**. It is the fast, deterministic "eyes and
hands" layer underneath whichever model or agent you already use.

## What happens in the demo

1. **Observe** — `snapshot` returns the task board's control tree (39 nodes, short refs).
2. **Set value** — `ValuePattern` writes `Ship English README` into *Task title*.
3. **Select priority** — `ExpandCollapse` opens the combo box, `SelectionItem` picks `High`.
4. **Toggle / select mode** — `TogglePattern` ticks *Notify team*; `SelectionItem` selects *Engineering*.
5. **Act + verify** — `InvokePattern` presses *Add task*; the result already contains the fresh tree
   and diff showing the new task, status line, and count.
6. **Second task / verify / reset** — the same loop adds another task, verifies the tree, and
   clears the list.

The HUD in the top-right corner shows the active backend, mode, action, result, and a rolling log.
It stays hidden while idle, lingers after each result, and auto-hides again.

## Quick start

Requirements: Windows 10 (1809+) or Windows 11, Python 3.9+. The fastest path is zero-install with
[uv](https://docs.astral.sh/uv/getting-started/installation/):

```powershell
uvx --from denn-computer-use denn-cu doctor
uvx --from denn-computer-use denn-cu demo
```

`denn-cu doctor` checks Python, Windows UI Automation, Tk/HUD, the desktop display, state and PATH.
`denn-cu demo` runs the in-memory fake backend and never touches the desktop. The canonical CLI
command is `denn-cu`; `denn-computer-use` is the package and MCP server name.

Prefer a regular install?

```powershell
python -m pip install denn-computer-use
denn-cu doctor
denn-cu demo
```

Or install the latest unreleased version from Git:
`pip install git+https://github.com/DennLiang/denn-computer-use.git`.

For development, clone the repository and install it in editable mode:

```powershell
git clone https://github.com/DennLiang/denn-computer-use.git
cd denn-computer-use
python -m pip install -e .
```

After a regular install, take a real snapshot of a window, list windows, or preview the HUD:

```powershell
denn-cu snapshot --app "Notepad" --json
denn-cu windows
denn-cu hud-preview --seconds 3 --effects
```

With `uvx`, run the same commands as `uvx --from denn-computer-use denn-cu ...`.

## Use as an MCP server

Add the stdio server to any MCP-compatible host. For step-by-step Claude Code, Codex, and generic host recipes, see [docs/setup.md](docs/setup.md).

Recommended zero-install entry:

```json
{
  "mcpServers": {
    "denn-computer-use": {
      "command": "uvx",
      "args": ["--from", "denn-computer-use", "denn-cu", "mcp"],
      "env": {
        "DENN_HUD": "1",
        "DENN_CONSENT": "1"
      }
    }
  }
}
```

If you installed the package with `pip`, use `"command": "denn-cu"` with `"args": ["mcp"]` instead.
If `denn-cu` is not on PATH, use `"command": "python"` with
`"args": ["-X", "utf8", "-m", "denn_computer_use", "mcp"]`.

| Tool | Purpose |
| --- | --- |
| `status` | backend, capabilities, pause/consent state, pause hotkey |
| `list_windows` | visible top-level windows with ids, pid, title, bounds |
| `snapshot` | compact UIA tree for a window (`window_id` or `app`), with short refs |
| `act` | one action (`click`, `set_value`, `type`, `focus`, `toggle`, `check`, `uncheck`, `select`, `expand`, `collapse`, `scroll`, `wait`, `press`, `key`, `pointer_click`); returns result + fresh snapshot + diff |
| `pause` / `resume` | pause or resume write actions across processes |
| `capture` | full-screen PNG screenshot, or start/stop the yellow recording frame |
| `session_resume` | rebind a saved session after reconnecting |

Typical loop for an agent:

1. `status` → confirm backend and pause state.
2. `list_windows` → find the target `window_id` (or resolve by `app`).
3. `snapshot` → read the control tree and pick a ref.
4. `act` → execute one action; inspect the returned diff.
5. Repeat 3–4 until done. For agent-facing guidance, see
   [skills/denn-computer-use/SKILL.md](skills/denn-computer-use/SKILL.md).

## How it works

```text
agent / MCP host
      │  snapshot / act
      ▼
Session ── ref binding ── diff ── pause & consent guards ── HUD events
      │
      ▼
Capability ladder:  programmatic → semantic (UIA tree) → window_message → vision → refuse
      │
      ▼
Backend:  Windows UI Automation (batched cache traversal)  |  in-memory fake backend
      │
      ▼
Win32 helpers: window enumeration, real pointer/keyboard input, global pause hotkey
```

- **Snapshot-scoped refs:** `snapshot` assigns short refs (`e1`, `e2`, …) to actionable nodes and
  keeps the backing UIA elements in the session. A later `act` validates the ref against the
  current snapshot before touching anything.
- **Batched traversal:** the UIA backend asks for all relevant properties in one cache request per
  walk instead of making a cross-process call per property, which is where most of the speedup
  comes from.
- **Explicit fallback ladder:** `programmatic` → `semantic` → `window_message` → `vision` →
  `refuse`. The vision rung is a policy placeholder today; denn refuses rather than guessing
  coordinates when a control is unreachable.
- **Read-only by construction:** `snapshot`, `status`, `list_windows`, and `capture` never mutate
  the desktop; every write action goes through pause and consent checks.

See [docs/design.md](docs/design.md) for the object model, protocol, error codes, and backend
notes.

## Safety and human control

- **Pause anytime:** press `Ctrl+Alt+P` (fallback chords: `Ctrl+Alt+Shift+P`, `Ctrl+Alt+F9`,
  `Ctrl+Shift+F10`) or run `denn-cu pause`. While paused, every write action returns
  `PAUSED_BY_USER`; read-only tools and `wait` still work. Resume with the hotkey, `denn-cu resume`,
  or the MCP `resume` tool.
- **Takeover consent:** before real mouse/keyboard input (`type`, `press`, `key`, `pointer_click`,
  or the keyboard fallback for `set_value`), a top-most dialog asks the person to Allow or Deny,
  with a 10-second auto-allow countdown. Touching the mouse or keyboard during the countdown keeps
  control with the person (`USER_CONTROL`). Denying returns `CONTROL_DENIED`.
- **HUD visibility:** a read-only, click-through panel shows what the agent is doing. It stays
  hidden at startup and after idle, never takes focus, and is excluded from screenshots and screen
  recordings by default.
- **Opt-out switches:** `DENN_CONSENT=0` disables the consent dialog for tests/unattended
  automation; `DENN_HUD=0` hides the HUD.

## Reproduce the demo

The demo is generated from a real recording, not hand-animated:

```powershell
# 1. record the real stdio MCP session against tools/demo_app.ps1 (needs ffmpeg on PATH)
python -X utf8 tools/record_demo.py

# 2. cut/caption the capture, render intro/outro cards, GIF, and poster
python -X utf8 tools/render_demo.py
```

Outputs land in `docs/assets/` (`demo.mp4`, `demo.gif`, `demo-poster.png`); the raw recording and
timeline stay in ignored `var/`. The demo app is a self-contained WPF task board with rich UIA
patterns (`tools/demo_app.ps1`), so anyone can re-record the same walkthrough on their machine.

## Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `DENN_HUD` | on for MCP | `0` disables the HUD entirely |
| `DENN_HUD_LINGER_MS` | `2500` | how long the panel stays after the last result |
| `DENN_HUD_ALPHA` | `0.66` | panel background opacity (`0.35`–`0.95`) |
| `DENN_HUD_EXCLUDE` | `1` | exclude HUD/effects from capture via `WDA_EXCLUDEFROMCAPTURE` (`0` for previews/recordings) |
| `DENN_HUD_EFFECTS` | `1` | master effect switch; `DENN_HUD_RIPPLE/FRAME/KEYCAP/HIGHLIGHT/GLOW=0` disables one |
| `DENN_HUD_LABEL` / `DENN_HUD_ACCENT` | auto | identity label / accent colour |
| `DENN_CAPTURE_DIR` | state dir `captures/` | default output directory for `capture` screenshots |
| `DENN_CONSENT` | on for `uia`, off for `fake` | `0` auto-allows (tests/E2E), `1` forces the dialog |
| `DENN_CONSENT_COUNTDOWN` | `10` | consent countdown in seconds; `0` allows without asking |
| `DENN_CONSENT_IDLE` | `10` | idle seconds required before asking again after a denial |
| `DENN_PAUSE_HOTKEY` | fallback chain | explicit pause hotkey, e.g. `ctrl+alt+p` |
| `DENN_STATE_DIR` | `~/.denn-computer-use` | shared state: `control.json`, `sessions/`, `captures/` |

## CLI reference

| Command | Purpose |
| --- | --- |
| `denn-cu doctor [--json]` | check Python, UIA, Tk/HUD, display, state and PATH |
| `denn-cu demo [--hud] [--json]` | scripted in-memory demo of snapshot/act/diff |
| `denn-cu windows [--json]` | list visible top-level windows |
| `denn-cu snapshot --app NAME [--json]` | take a UIA snapshot of a window |
| `denn-cu backends` | show available backends |
| `denn-cu mcp [--backend fake\|uia] [--no-hud]` | run the stdio MCP server |
| `denn-cu hud-preview [--seconds N] [--effects]` | preview HUD and visual effects |
| `denn-cu screenshot [--out PATH] [--json]` | capture the screen to PNG |
| `denn-cu pause [--reason TEXT] [--seconds N]` | pause desktop control |
| `denn-cu resume` | resume desktop control |

## Tests

```powershell
python -X utf8 -m unittest discover -s tests -q
python -X utf8 tools/mcp_e2e.py --hold 0   # real UIA + stdio MCP smoke test
python -X utf8 tools/benchmark.py          # reproducible latency numbers
```

Set `DENN_TEST_GUI=1` to include Tk HUD integration tests on Windows. CI runs the unit suite on
Windows with Python 3.9 and 3.12.

## Project structure

```text
denn_computer_use/
  errors.py          unified error codes (DennError)
  models.py          Node / Snapshot / Ref / Action / ActResult / SnapshotDiff
  session.py         snapshot / act / ref checks / diffs / HUD events / pause guards
  session_store.py   atomic JSON session persistence
  control.py         shared pause flag control.json
  consent.py         takeover consent logic (dialog / auto / idle detection)
  consent_dialog.py  standalone Tk Allow/Deny dialog subprocess
  hotkey.py          global pause hotkey listener with fallback chords
  mcp_server.py      stdio MCP server
  ladder.py          capability ladder and routing policy
  hud.py             top-right HUD, glow, ripple, keycap, highlight, capture frame
  capture.py         pure-stdlib GDI screen capture to PNG
  doctor.py          first-run diagnostics for `denn-cu doctor`
  cli.py             denn-cu CLI
  backends/
    base.py          Backend interface
    fake.py          in-memory demo backend
    uia.py           Windows UI Automation backend (cached traversal)
    _win32.py        Win32 helpers: real click, eased pointer, keyboard, observers
tools/
  demo_app.ps1       WPF task board used for the recorded demo
  record_demo.py     records a real stdio MCP session + timeline
  render_demo.py     ffmpeg post-production for demo.mp4 / demo.gif / poster
  benchmark.py       reproducible UIA latency benchmark
  uia_sandbox.py     Win32 component sandbox for integration tests
  mcp_e2e.py         end-to-end stdio MCP smoke test
tests/               unittest suite
docs/
  design.md          object model, protocol, error codes, ladder, backend notes
  references.md      related projects and design credits
  assets/            demo.mp4, demo.gif, demo-poster.png
```

## Roadmap

- CDP/DOM backend for browser automation (share the same snapshot/act protocol).
- Batch actions to cut round trips for repetitive forms.
- Safety policies (domain/app allowlists, confirmation rules) layered over the session.
- Optional vision fallback for canvas/owner-drawn controls that expose no UIA patterns.
- More example recordings and agent recipes.

## Glama

Browse the [denn-computer-use Glama listing](https://glama.ai/mcp/servers/DennLiang/denn-computer-use) to inspect the server's tools and quality score, or test it online with [Glama MCP Inspector](https://glama.ai/mcp/inspector).

## Contributing

Contributions are welcome — bug reports, new backends, tests, docs, and demo scenarios. Good first
issues are tagged [`good first issue`](https://github.com/DennLiang/denn-computer-use/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22):
CDP/DOM backend scaffolding, macOS/Linux backend research, additional UIA edge-case tests, docs
improvements, and example agent recipes. Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a
pull request; keep the runtime standard-library only and semantic actions mouse-free.

## License

[MIT](LICENSE)
