# KWin MCP wheel for JamesOS

Source: [jheinem1/kwin-mcp-mcp2 at 9e4c3d2](https://github.com/jheinem1/kwin-mcp-mcp2/tree/9e4c3d25d1c693aaac5295fb258135c9aea3cdf6).
The only source-tree change for this build is the local distribution version in
`pyproject.toml` from `0.7.1+mcp2` to `0.7.1+mcp2.jamesos.2`. The bundled wheel
was built in Boat with `SOURCE_DATE_EPOCH=1796686721 uv build --wheel --force-pep517`.
Its SHA-256 is pinned in the installer, and its MIT license ships alongside it.

The [Linux qualification](https://github.com/jheinem1/kwin-mcp-mcp2/blob/9e4c3d25d1c693aaac5295fb258135c9aea3cdf6/docs/MACOS_COMPUTER_USE_PARITY.md)
covers guarded semantic text editing and exact Qt window actions in private test
sessions. The image ships the wheel and installer. Exact Qt actions require the
opted-in private compositor and app registration documented upstream.
