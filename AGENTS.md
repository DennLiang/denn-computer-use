# denn-computer-use — collaboration guide

## What this is

An accessibility-tree-first computer-use layer for AI agents: eyes and hands,
**with no model inside**. Planning stays in the caller (an MCP host, Claude
Code, Codex, etc.).

## Common commands (Windows, stdlib only)

```powershell
python -X utf8 -m denn_computer_use demo            # in-memory demo
python -X utf8 -m denn_computer_use demo --hud      # with the top-right HUD
python -X utf8 -m denn_computer_use hud-preview     # HUD only
python -X utf8 -m denn_computer_use snapshot --app "Notepad" --json
python -m unittest discover -s tests -v             # unit tests
```

Set `DENN_TEST_GUI=1` to enable Tk HUD lifecycle tests on Windows.
Keep the code runnable on Python 3.9+; the core has no third-party
dependencies (the UIA backend uses `ctypes`).

## Hard rules (when changing code)

1. **No model / no LLM calls / no planning** — observation, action, and
   verification only.
2. **Refs are bound to snapshots** — a ref with `@sid:` may only be used on the
   current snapshot, otherwise `REF_OUT_OF_SNAPSHOT`; missing targets return
   `NOT_FOUND`; failed pre-action relocation returns `STALE_REF`; ambiguous
   multi-window matches return `AMBIGUOUS_TARGET`. Never fuzzy-match or guess
   coordinates.
3. **Headless by default** — do not move the real cursor or steal foreground
   focus; headed behavior must be explicit.
4. **Validate before input** — target guard (re-resolve against the live tree)
   and layout guard (window moved or occluded -> send no input). If validation
   fails, send nothing.
5. **`act` defaults to `refresh=True`** — re-snapshot the same request after an
   action and return a diff; failures return `ok=false + error.code` instead of
   raising (only caller errors such as `INVALID_ARGS` raise).
6. **Semantic first, ladder fallback** — UIA tree and CDP DOM/AX are the same
   semantic tier; the slow tier is screenshot vision. See `ladder.py` and
   `docs/design.md`.
7. **HUD is read-only** — top-right, translucent, click-through, never steals
   focus; HUD failures must never affect the Session.
8. Update `docs/design.md` before changing behavior; record reference sources in
   `docs/references.md`.

## Layout

- `denn_computer_use/models.py` — Node / Snapshot / ref / Action / ActResult / SnapshotDiff
- `denn_computer_use/session.py` — snapshot / act / resolve / diff / HUD events
- `denn_computer_use/ladder.py` — tiers, plan_route, HUD mode labels
- `denn_computer_use/hud.py` — TkHud (Tk thread + Win32 click-through), RecordingHud, NullHud
- `denn_computer_use/backends/base.py` — Backend interface; `fake.py` — in-memory demo backend
- `denn_computer_use/cli.py` — denn-cu CLI
- `docs/design.md`, `docs/references.md`