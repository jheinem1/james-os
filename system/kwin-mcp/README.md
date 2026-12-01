# KWin MCP wheel for JamesOS

Source: [jheinem1/kwin-mcp-mcp2 at 957f6c8](https://github.com/jheinem1/kwin-mcp-mcp2/tree/957f6c8d743a074e42096dc00402108f7da86d78).
The only source-tree change for this build is the local distribution version in
`pyproject.toml`: `0.7.1+mcp2` to `0.7.1+mcp2.jamesos.1`. The bundled wheel
was built with uv 0.13.9 using `SOURCE_DATE_EPOCH=$(git show -s --format=%ct HEAD) uv build --wheel`.
Its SHA-256 is pinned in the installer. The corresponding MIT license is
shipped alongside the wheel.
