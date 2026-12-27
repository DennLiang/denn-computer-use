# Setup recipes

Connect denn-computer-use to an MCP host as a stdio server. You need Windows 10 (1809 or later) or Windows 11, and Python 3.9 or later.

## 1. Install

```powershell
python -m pip install denn-computer-use
denn-cu demo
```

The demo uses an in-memory fake backend and never touches the desktop. If `denn-cu` is not found, your Python scripts folder is probably not on `PATH`. Either add it to `PATH` and open a new terminal, or use the fallback command in the recipes below: `python -X utf8 -m denn_computer_use mcp`.

## 2. Claude Code

```powershell
claude mcp add denn-computer-use -e DENN_HUD=1 -e DENN_CONSENT=1 -- denn-cu mcp
```

If `denn-cu` is not on `PATH`, register the fallback instead:

```powershell
claude mcp add denn-computer-use -e DENN_HUD=1 -e DENN_CONSENT=1 -- python -X utf8 -m denn_computer_use mcp
```

Then start Claude Code and ask it to call the `status` tool, followed by `list_windows`.

## 3. Codex

```powershell
codex mcp add denn-computer-use --env DENN_HUD=1 --env DENN_CONSENT=1 -- denn-cu mcp
```

If `denn-cu` is not on `PATH`, register the fallback instead:

```powershell
codex mcp add denn-computer-use --env DENN_HUD=1 --env DENN_CONSENT=1 -- python -X utf8 -m denn_computer_use mcp
```

Then start Codex and ask it to call the `status` tool, followed by `list_windows`.

## 4. Generic MCP JSON host

Add this server entry to your host configuration:

```json
{
  "mcpServers": {
    "denn-computer-use": {
      "command": "denn-cu",
      "args": ["mcp"],
      "env": {
        "DENN_HUD": "1",
        "DENN_CONSENT": "1"
      }
    }
  }
}
```

If `denn-cu` is not on `PATH`, use `"command": "python"` with `"args": ["-X", "utf8", "-m", "denn_computer_use", "mcp"]` instead.

## 5. Verify

1. Call `status` and confirm the backend and pause state.
2. Call `list_windows` and confirm your visible top-level windows are listed.
3. Call `snapshot` for one window before trying any write action.

## Notes

- `DENN_HUD=1` shows the heads-up display while the server is active.
- `DENN_CONSENT=1` enables the consent guard for write actions.
- Windows UI Automation does not use macOS-style accessibility or screen-recording permission prompts. If `snapshot` sees a window but actions do not take effect, make sure the target window is not elevated while the MCP host is not (Windows UIPI can block input across integrity levels), and bring the window back on-screen if it was minimized.
- Keep personal file paths out of shared configuration snippets. Prefer `denn-cu` or `python` on `PATH` over a machine-specific absolute path.
