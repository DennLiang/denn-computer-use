# Support

Thanks for using denn-computer-use. This page explains where to look first and what details help maintainers reproduce problems with Windows UI Automation and the MCP server.

## Start with the documentation

Check the [README](README.md) and the guides in the `docs` folder first. Search existing issues before opening a new one, especially for application specific control tree problems.

## Asking a question

Open an issue with a clear title. Say which MCP client you are using, which Windows application you are trying to control, and what you expected the tool to observe or do.

## Reporting a bug

Please include:

- The denn-computer-use version, or the commit if you run from source.
- Your Windows version and Python version.
- The MCP client name and version, and how the server is launched.
- The target application name and version.
- The tool call that failed, with private values removed.
- The exact error message and relevant server output.
- Steps that reproduce the problem from a fresh snapshot.

For stale reference or verification problems, say what changed on screen between the snapshot and the action.

## Protect your screen content

Snapshots, screenshots, and control trees can contain document text, file paths, account names, and other private information. Review attachments before posting and replace private values with invented examples where you can. Never include passwords, tokens, or API keys.

## Security reports

Do not post exploit details or private screen content in a public issue. Open a minimal issue asking for a private reporting route, without describing how to trigger the problem, so that details can be shared safely.
