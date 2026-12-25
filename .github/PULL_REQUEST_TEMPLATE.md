## What changed

<!-- A short description of the change and the problem it solves. -->

## Checklist

- [ ] Tests pass locally: `python -X utf8 -m unittest discover -s tests -q`
- [ ] For UIA/MCP behavior changes: `python -X utf8 tools/mcp_e2e.py --hold 0` passes
- [ ] Runtime code stays standard-library only
- [ ] Semantic actions do not move the cursor or steal focus
- [ ] Docs updated (`README.md` / `docs/design.md` / `skills/denn-computer-use/SKILL.md`) if behavior or tool schemas changed
- [ ] No secrets, personal paths, or machine-specific config committed