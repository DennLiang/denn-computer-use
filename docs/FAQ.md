# Frequently asked questions

## What is denn-computer-use?

It is an MCP server that gives an AI agent computer use tools, so the agent can inspect and control a desktop session through a defined tool interface.

## How do I set it up?

Install it with `python -m pip install denn-computer-use`. Then see [README.md](../README.md) and [docs/setup.md](setup.md) for host configuration and verification. `server.json` is MCP Registry publisher metadata, not a client setup guide, and you should not install from `pyproject.toml`.

## Why can the agent see the screen but not click or type?

This is a Windows project and it uses Windows UI Automation, which does not use macOS style accessibility, input monitoring, or screen recording permissions. Check instead for the real failure modes: an elevated target app with a non-elevated host process (UIPI blocks input across integrity levels), a minimised or occluded window, the secure desktop or a UAC prompt, a locked or non-interactive desktop session, and UIA or COM errors from the target app. Also check that the target window is focused and in the foreground. Test with a harmless target window first.

## What if screenshots are blank or stale?

Check that the desktop is unlocked and in an interactive session, confirm the display is awake, and note whether you use multiple monitors or display scaling. Include those details, plus your operating system version, in a bug report.

## Is it safe to let an agent control my desktop?

Use a separate user account or virtual machine for experiments, keep backups, and review actions before allowing destructive commands. Do not give the agent access to password managers, banking sessions or private documents unless you understand the risk.

## How do I run the tests?

Run the test command from [CONTRIBUTING.md](../CONTRIBUTING.md):

```powershell
python -X utf8 -m unittest discover -s tests -q
```

Some desktop tests may need a real graphical session, so note which ones you skipped.

## What should a bug report include?

Include your operating system, Python version, MCP client, server command, steps to reproduce, expected behaviour, actual behaviour and logs with secrets and private screen content removed.
