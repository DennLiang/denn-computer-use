# Contributing

Thanks for considering a contribution to denn-computer-use.

## Good first contributions

- **New backends:** CDP/DOM, macOS Accessibility, or Linux AT-SPI adapters that
  implement the `Backend` interface in `denn_computer_use/backends/base.py`.
- **Tests:** UIA edge cases, consent/pause state transitions, HUD rendering, and
  end-to-end MCP scenarios.
- **Docs:** setup guides, troubleshooting notes, and agent usage examples.
- **Bug reports:** include your Windows version, Python version, the MCP/CLI
  command you ran, and the relevant snapshot or error text (redact private data).

## Development setup

Requirements: Windows 10/11 and Python 3.9+.

```powershell
python -m pip install -e .
$env:DENN_TEST_GUI = "1"
python -X utf8 -m unittest discover -s tests -q
```

Run the end-to-end smoke test (opens a sandbox window and Calculator):

```powershell
python -X utf8 tools/mcp_e2e.py --hold 0
```

## Guidelines

- Keep the package **standard-library only** at runtime.
- Semantic actions (`set_value`, `invoke`, `select`, ...) must not move the real
  cursor or steal focus; reserve real mouse/keyboard input for explicit actions
  and route it through the consent dialog.
- Add or update tests for behavior changes, and keep existing snapshots/error
  codes stable unless the change is intentional and documented.
- Update `README.md`, `docs/design.md`, and `skills/denn-computer-use/SKILL.md`
  when you change tool schemas or user-facing behavior.
- Use clear English in code, comments, docs, and UI strings.

## Pull request checklist

1. Tests pass locally (`unittest discover` and, when relevant, `tools/mcp_e2e.py`).
2. No secrets, personal paths, or machine-specific configuration are committed.
3. The change is focused; unrelated refactors are split into separate PRs.

## License

By contributing, you agree that your contributions are licensed under the MIT
License (see [LICENSE](LICENSE)).