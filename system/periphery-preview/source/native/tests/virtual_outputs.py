"""Two synthetic monitors using the saved JamesOS layout's dimensions only."""
import json
from pathlib import Path


def seed_dual_4k(home, count):
    # KWin 6.8 --scale changes the virtual framebuffer's size, but leaves its
    # desktop scale at one. Seed just the two virtual connectors in a new home.
    if (count != 2 or home is None or home.resolve().parent != Path("/tmp")
            or not home.name.startswith("kwin-mcp-home-")
            or (home / ".config").resolve() != home / ".config"):
        raise RuntimeError("Expected two virtual outputs in a disposable test home")
    mode = {"basic": {"width": 3840, "height": 2160, "refreshRate": 60000}, "flags": 1}
    outputs = [{"connectorName": f"Virtual-{i}", "scale": 2, "transform": "Normal",
                "mode": mode} for i in range(2)]
    positions = [{"outputIndex": i, "position": {"x": 1920 * i, "y": 0},
                  "priority": i, "enabled": True, "replicationSource": ""} for i in range(2)]
    with (home / ".config/kwinoutputconfig.json").open("x") as file:
        json.dump([{"name": "outputs", "data": outputs},
                   {"name": "setups", "data": [{"lidClosed": False, "outputs": positions}]}], file)


def verify_dual_4k(support, bus, out):
    from kwin_mcp.screenshot import capture_output_dbus
    from PIL import Image

    (out / "virtual-outputs.txt").write_text(support)
    assert "Name: KWin::VirtualBackend" in support
    for i in range(2):
        name = f"Virtual-{i}"
        block = support.split(f"Name: {name}\n", 1)[1].split("\nScreen ", 1)[0].splitlines()
        assert f"Geometry: {1920 * i},0,1920x1080" in block and "Scale: 2" in block, block
        shot = out / f"before-{name}.png"
        capture_output_dbus(bus, name, shot)
        with Image.open(shot) as image:
            assert image.size == (3840, 2160), image.size
