# KWin MCP wheel for JamesOS

This bundle uses [jheinem1/kwin-mcp-mcp2 at 16e0ab3](https://github.com/jheinem1/kwin-mcp-mcp2/tree/16e0ab39241d430737a8493f53ef69300f880699).
The only build-time source change is the distribution version in
`pyproject.toml`, from `0.7.1+mcp2` to `0.7.1+mcp2.jamesos.6`.

Two clean builds in Boat with uv 0.12.0 and uv_build 0.11.33 produced the
same wheel. To reproduce the build after setting the local version, run

```sh
printf '%s\n' 'uv_build==0.11.33' > build-constraint.txt
SOURCE_DATE_EPOCH=1797378102 uv build --wheel --force-pep517 --build-constraint build-constraint.txt
```

The installer verifies SHA-256
`4f591dc3a8600d396305d60712a5a8303c7c3d9ff638c9025847d57fe866eeee`.
The MIT license ships with the wheel.

The default MCP and CLI entry points remain available. The optional
[agent profile](https://github.com/jheinem1/kwin-mcp-mcp2/blob/16e0ab39241d430737a8493f53ef69300f880699/docs/AGENT_WINDOW_CONTROL.md)
uses `kwin-mcp --agent`. Attachment starts read-only. KDE's temporary
Remote Desktop grant covers the seat. The agent restricts foreground
input to the approved active window UUID and requires a fresh window
image and explicit permission for each action.
The owned virtual session retains its separate foreground controls.
The image also installs the wheel's hidden desktop entry so the KDE
prompt can name KWin MCP. This entry grants no input permissions.
Exact native Qt actions require the separate, opt-in private bridge.
This bundle does not install compositor plugins.
