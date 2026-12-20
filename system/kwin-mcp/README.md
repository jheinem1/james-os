# KWin MCP wheel for JamesOS

This bundle uses [jheinem1/kwin-mcp-mcp2 at 558c46a](https://github.com/jheinem1/kwin-mcp-mcp2/tree/558c46a35b9c3835b835fd7543633d4afcbfb9b1).
The only build-time source change is the distribution version in
`pyproject.toml`, from `0.7.1+mcp2` to `0.7.1+mcp2.jamesos.7`.

Two clean builds with uv 0.13.13 and uv_build 0.11.33 produced the
same wheel. To reproduce the build after setting the local version, run

```sh
printf '%s\n' 'uv_build==0.11.33' > build-constraint.txt
SOURCE_DATE_EPOCH=1797737108 uv build --wheel --force-pep517 --build-constraint build-constraint.txt
```

The installer verifies SHA-256
`3d09fe0835873462a76d703724912adf7d293263b2d4572bb9790a7902a77167`.
The MIT license ships with the wheel.

The default MCP and CLI entry points remain available. The optional
[agent profile](https://github.com/jheinem1/kwin-mcp-mcp2/blob/558c46a35b9c3835b835fd7543633d4afcbfb9b1/docs/AGENT_WINDOW_CONTROL.md)
uses `kwin-mcp --agent`. Attachment starts read-only. KDE's temporary
Remote Desktop grant covers the seat. The agent restricts foreground
input to the approved active window UUID and requires a fresh window
image, explicit permission and step-by-step verification. With approval,
it can switch focus to a known window before authorization. A live batch
permits at most three actions, with a pointer gesture allowed only first.
The owned virtual session retains its separate foreground controls.
The image also installs the wheel's hidden desktop entry so the KDE
prompt can name KWin MCP. This entry grants no input permissions.
Exact native Qt actions require the separate, opt-in private bridge.
This bundle does not install compositor plugins.
