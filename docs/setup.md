# Setup recipes

Connect denn-computer-use to an MCP host as a stdio server. You need Windows 10 (1809 or later) or Windows 11.

The canonical CLI command is `denn-cu`; `denn-computer-use` is the PyPI package and MCP server name. The recommended zero-install path runs `denn-cu` with `uvx`; a normal `pip install` is kept as an alternative.

## 1. Run without installing (recommended)

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) once if you do not already have it, then run:

```powershell
uvx --from denn-computer-use denn-cu doctor
uvx --from denn-computer-use denn-cu demo
```

`uvx` downloads the latest PyPI release into an isolated cache and runs `denn-cu` without changing your Python environment. `doctor` checks Python, Windows UI Automation, Tk/HUD, the desktop display, state and PATH; `demo` uses the in-memory fake backend and never touches the desktop.

If you prefer a regular install:

```powershell
python -m pip install denn-computer-use
denn-cu doctor
denn-cu demo
```

If `denn-cu` is not found after `pip install`, your Python scripts folder is probably not on `PATH`. Either add it to `PATH` and open a new terminal, or use the module fallback: `python -X utf8 -m denn_computer_use <command>` (for example `python -X utf8 -m denn_computer_use mcp`).

## 2. Claude Code

Zero-install (recommended):

```powershell
claude mcp add denn-computer-use -e DENN_HUD=1 -e DENN_CONSENT=1 -- uvx --from denn-computer-use denn-cu mcp
```

If you installed the package with `pip`, use `denn-cu` directly:

```powershell
claude mcp add denn-computer-use -e DENN_HUD=1 -e DENN_CONSENT=1 -- denn-cu mcp
```

If neither `uvx` nor `denn-cu` is on `PATH`, register the module fallback:

```powershell
claude mcp add denn-computer-use -e DENN_HUD=1 -e DENN_CONSENT=1 -- python -X utf8 -m denn_computer_use mcp
```

Then start Claude Code and ask it to call the `status` tool, followed by `list_windows`.

## 3. Codex

Zero-install (recommended):

```powershell
codex mcp add denn-computer-use --env DENN_HUD=1 --env DENN_CONSENT=1 -- uvx --from denn-computer-use denn-cu mcp
```

If you installed the package with `pip`, use `denn-cu` directly:

```powershell
codex mcp add denn-computer-use --env DENN_HUD=1 --env DENN_CONSENT=1 -- denn-cu mcp
```

If neither `uvx` nor `denn-cu` is on `PATH`, register the module fallback:

```powershell
codex mcp add denn-computer-use --env DENN_HUD=1 --env DENN_CONSENT=1 -- python -X utf8 -m denn_computer_use mcp
```

Then start Codex and ask it to call the `status` tool, followed by `list_windows`.

## 4. Generic MCP JSON host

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

If you installed the package with `pip`, use `"command": "denn-cu"` with `"args": ["mcp"]` instead. If `denn-cu` is not on `PATH`, use `"command": "python"` with `"args": ["-X", "utf8", "-m", "denn_computer_use", "mcp"]`.

## 5. Verify

1. Run `denn-cu doctor` (or `uvx --from denn-computer-use denn-cu doctor`) and check that there are no `[fail]` lines.
2. Call `status` and confirm the backend and pause state.
3. Call `list_windows` and confirm your visible top-level windows are listed.
4. Call `snapshot` for one window before trying any write action.

## Notes

- `DENN_HUD=1` shows the heads-up display while the server is active.
- `DENN_CONSENT=1` enables the consent guard for write actions.
- Windows UI Automation does not use macOS-style accessibility or screen-recording permission prompts. If `snapshot` sees a window but actions do not take effect, make sure the target window is not elevated while the MCP host is not (Windows UIPI can block input across integrity levels), and bring the window back on-screen if it was minimized.
- Keep personal file paths out of shared configuration snippets. Prefer `uvx --from denn-computer-use denn-cu`, `denn-cu`, or the `python` module fallback over a machine-specific absolute path.