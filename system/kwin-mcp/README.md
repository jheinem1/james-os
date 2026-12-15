# KWin MCP wheel for JamesOS

This bundle uses [jheinem1/kwin-mcp-mcp2 at b1d26d3](https://github.com/jheinem1/kwin-mcp-mcp2/tree/b1d26d3002ca7d3e4c473aeb71f5d160c1881d7d).
The only build-time source change is the distribution version in
`pyproject.toml`, from `0.7.1+mcp2` to `0.7.1+mcp2.jamesos.5`.

Two clean builds in Boat with uv 0.12.0 and uv_build 0.11.33 produced the
same wheel. To reproduce the build after setting the local version, run

```sh
printf '%s\n' 'uv_build==0.11.33' > build-constraint.txt
SOURCE_DATE_EPOCH=1797370448 uv build --wheel --force-pep517 --build-constraint build-constraint.txt
```

The installer verifies SHA-256
`edd973fbace836edda7e0939d3e26f0a47b69f18020bc5e3dabefe6b154b48c2`.
The MIT license ships with the wheel.

The default MCP and CLI entry points remain available. The optional
[agent profile](https://github.com/jheinem1/kwin-mcp-mcp2/blob/b1d26d3002ca7d3e4c473aeb71f5d160c1881d7d/docs/AGENT_WINDOW_CONTROL.md)
uses `kwin-mcp --agent`. Foreground input requires an owned virtual session.
Exact native Qt actions require the separate, opt-in private bridge.
This bundle does not install compositor plugins.
