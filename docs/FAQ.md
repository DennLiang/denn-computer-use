# Frequently asked questions

## What is denn-computer-use?

It is an MCP server that gives an AI agent computer use tools, so the agent can inspect and control a desktop session through a defined tool interface.

## How do I set it up?

Follow the README and the server configuration in `server.json`. Install the Python package from `pyproject.toml`, then register the server with your MCP client using the command shown in the docs.

## Why can the agent see the screen but not click or type?

Desktop control usually needs operating system permission for accessibility, input monitoring or screen recording. Grant the permission to the terminal or app that launches the server, restart that app, and test with a harmless target window first.

## What if screenshots are blank or stale?

Check screen recording permission, confirm the display is awake and unlocked, and note whether you use multiple monitors or display scaling. Include those details, plus your operating system version, in a bug report.

## Is it safe to let an agent control my desktop?

Use a separate user account or virtual machine for experiments, keep backups, and review actions before allowing destructive commands. Do not give the agent access to password managers, banking sessions or private documents unless you understand the risk.

## How do I run the tests?

Run the Python tests in the `tests` folder with the test command from the README or `CONTRIBUTING.md`. Some desktop tests may need a real graphical session, so note which ones you skipped.

## What should a bug report include?

Include your operating system, Python version, MCP client, server command, steps to reproduce, expected behaviour, actual behaviour and logs with secrets and private screen content removed.
