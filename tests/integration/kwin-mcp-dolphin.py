"""Create and trash one folder using Dolphin in an isolated public MCP session."""

import argparse
import json
import os
from pathlib import Path
import re
import select
import shlex
import stat
import subprocess
import time
from urllib.parse import unquote

NAME = "KWin MCP Demo"


class Client:
    def __init__(self, process):
        self.process = process
        self.request_id = 0

    def request(self, method, params=None, *, notify=False):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notify:
            self.request_id += 1
            message["id"] = self.request_id
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        if notify:
            return None
        if not select.select([self.process.stdout], [], [], 25)[0]:
            raise TimeoutError(method)
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError(f"{method}: MCP closed its output")
        response = json.loads(line)
        if response.get("id") != self.request_id or "error" in response:
            raise RuntimeError(response)
        return response["result"]

    def call(self, tool, **arguments):
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        message = "\n".join(
            part["text"] for part in result.get("content", []) if part["type"] == "text"
        )
        print(json.dumps({"tool": tool, "arguments": arguments, "result": message}), flush=True)
        if result.get("isError"):
            raise RuntimeError(f"{tool}: {message}")
        return message

    def key(self, key):
        if not self.call("keyboard_key", key=key).startswith("Pressed: "):
            raise RuntimeError(f"Dolphin did not receive {key}")

    def find(self, query="", **arguments):
        return self.call("find_ui_elements", query=query, app_name="dolphin", **arguments)

    def invoke(self, query, action):
        result = self.call("invoke_ui_action", query=query, action=action, app_name="dolphin")
        if f'Invoked {action!r}' not in result:
            raise RuntimeError(f"Could not {action} {query}")

    def wait_for_exact(self, query, prefix, **arguments):
        for _ in range(10):
            rows = self.find(query, limit=20, **arguments)
            matches = [row for row in rows.splitlines() if row.startswith(prefix)]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                break
            time.sleep(0.25)
        raise RuntimeError(f"Did not find exactly one {prefix}")


def wait_for(verify):
    for _ in range(30):
        result = verify()
        if result:
            return result
        time.sleep(0.2)
    raise RuntimeError("Timed out waiting for the expected filesystem state")


def owned_directory(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or any(path.iterdir()):
        raise RuntimeError(f"Expected an empty, owned directory: {path}")
    return info


def verify_trash(home, target):
    trash = home / ".local/share/Trash"
    matches = []
    for entry in (trash / "info").glob("*.trashinfo"):
        metadata = entry.read_text().splitlines()
        if not any(
            row.startswith("Path=") and unquote(row.removeprefix("Path=")) == str(target)
            for row in metadata
        ):
            continue
        info = owned_directory(trash / "files" / entry.stem)
        if info is not None:
            matches.append(info)
    if len(matches) > 1:
        raise RuntimeError("Multiple Trash records refer to the demonstration path")
    return matches[0] if matches else None


def bounds(row):
    return tuple(map(int, re.search(r"(-?\d+),(-?\d+),(\d+)x(\d+)", row).groups()))


def contains_center(area, row):
    left, top, width, height = area
    x, y, item_width, item_height = bounds(row)
    return (
        item_width > 0 and item_height > 0
        and left <= x + item_width // 2 < left + width
        and top <= y + item_height // 2 < top + height
    )


def run_dolphin(client, desktop, socket_dir, recovery=None, start_stock_registry=False):
    target = desktop / NAME
    if recovery is None:
        if os.path.lexists(target):
            raise RuntimeError(f"Refusing to replace an existing path: {target}")
    else:
        original = owned_directory(target)
        if original is None or (original.st_dev, original.st_ino) != recovery:
            raise RuntimeError("The recovery tuple does not identify the folder from this run")

    dolphin = shlex.join(("/usr/bin/dolphin", "--new-window", str(desktop)))
    started = client.call(
        "session_start",
        app_command="" if start_stock_registry else dolphin,
        isolate_home=True,
        screen_width=1000,
        screen_height=760,
    )
    try:
        socket = re.search(r"Wayland socket: (wayland-mcp-[a-f0-9]{32})$", started, re.M)
        home = re.search(r"^Isolated home: (.+)$", started, re.M)
        if not socket or not home or "Input backend: KWin EIS" not in started:
            raise RuntimeError("Did not start an isolated session with an input backend")
        socket_path = socket_dir / socket[1]
        if not socket_path.is_socket():
            raise RuntimeError("The new Wayland socket is absent from the private runtime directory")
        home = Path(home[1])
        if start_stock_registry:
            reply = client.call(
                "dbus_call",
                service="org.a11y.Bus",
                path="/org/a11y/bus",
                interface="org.a11y.Bus",
                method="GetAddress",
            )
            address = re.search(r'string "(unix:path=[^",]+,guid=[0-9a-f]{32})"', reply)
            expected_path = socket_dir / "at-spi/bus"
            if not address or not address[1].startswith(f"unix:path={expected_path},"):
                raise RuntimeError("The accessibility bus is outside the private runtime directory")
            accessibility_env = {"AT_SPI_BUS_ADDRESS": address[1]}
            client.call(
                "launch_app", command="/usr/libexec/at-spi2-registryd", env=accessibility_env
            )
            client.call("launch_app", command=dolphin, env=accessibility_env)
        time.sleep(1)
        client.key("ctrl+m")
        windows = json.loads(client.call("kwin_windows").split("\n", 1)[1])
        if len(windows["windows"]) != 1 or len(windows["outputs"]) != 1:
            raise RuntimeError("Expected a single Dolphin window on its private output")
        window = windows["windows"][0]
        caption = f"{desktop.name} — Dolphin"
        if not (
            window["resource_class"] == "org.kde.dolphin"
            and window["caption"] == caption
            and window["active"]
            and windows["outputs"][0]["scale"] == 1
        ):
            raise RuntimeError("Dolphin or its isolated geometry could not be verified")

        frame = client.wait_for_exact(caption, f'frame "{caption}" ')
        _, _, client_width, client_height = bounds(frame)
        geometry = window["geometry"]
        decoration = geometry["height"] - client_height
        if not (geometry["width"] == client_width and 0 <= decoration <= 45):
            raise RuntimeError("Cannot map the isolated Dolphin coordinates")

        if recovery is None:
            file_menu = client.wait_for_exact("File", 'menu item "File" ')
            x, y, width, height = bounds(file_menu)
            if width <= 0 or height <= 0:
                raise RuntimeError("The Dolphin File menu is not visible")
            client.call(
                "mouse_click",
                x=geometry["x"] + x + width // 2,
                y=geometry["y"] + decoration + y + height // 2,
            )
            client.key("Down")
            client.key("Right")
            client.wait_for_exact("Folder...", 'menu item "Folder..." ')
            client.invoke("Folder...", "Press")
            client.wait_for_exact("New Folder", 'dialog "Create New Folder — Dolphin" ')
            client.wait_for_exact("Create new folder in", f'label "Create new folder in ‘{desktop}’:" ')
            client.key("ctrl+a")
            client.call("keyboard_type", text=NAME)
            if os.path.lexists(target):
                raise RuntimeError("Path appeared before the new-folder dialog was submitted")
            client.key("Return")
            original = wait_for(lambda: owned_directory(target))
            print(json.dumps({"created": str(target), "device": original.st_dev, "inode": original.st_ino}), flush=True)

        view = bounds(client.wait_for_exact(desktop.name, f'list "{desktop.name}" ', states=["showing"]))
        item = client.wait_for_exact(NAME, f'list item "{NAME}" ', states=["showing"])
        active = json.loads(client.call("kwin_windows").split("\n", 1)[1])["windows"]
        if active != [window]:
            raise RuntimeError("Dolphin changed geometry or focus before selecting the folder")
        x, y, width, height = bounds(item)
        item_x, item_y = x + width // 2, y + height // 2
        if not contains_center(view, item):
            raise RuntimeError("The created folder is outside the visible Dolphin view")
        client.call(
            "mouse_click", x=geometry["x"] + item_x, y=geometry["y"] + decoration + item_y
        )
        selected = client.find("", states=["selected", "showing"], limit=20)
        selected_items = [
            line for line in selected.splitlines()
            if line.startswith("list item ") and contains_center(view, line)
        ]
        if len(selected_items) != 1 or not selected_items[0].startswith(f'list item "{NAME}" '):
            raise RuntimeError("The created directory is not the only selected file")
        current = owned_directory(target)
        if current is None or (current.st_dev, current.st_ino) != (original.st_dev, original.st_ino):
            raise RuntimeError("The selected directory was replaced")
        client.key("Delete")

        for _ in range(8):
            if not os.path.lexists(target):
                break
            rows = client.find("Move to Trash", states=["showing"], limit=12).splitlines()
            if any(row.startswith('dialog "Move to Trash — Dolphin" ') for row in rows):
                if not any(row.startswith('button "Move to Trash" ') for row in rows):
                    raise RuntimeError("Dolphin's Trash confirmation action is unavailable")
                current = owned_directory(target)
                if current is None or (current.st_dev, current.st_ino) != (original.st_dev, original.st_ino):
                    raise RuntimeError("The pending Trash target was replaced")
                client.invoke("Move to Trash", "Press")
                break
            time.sleep(0.25)
        trashed = wait_for(lambda: not os.path.lexists(target) and verify_trash(home, target))
        print(
            json.dumps(
                {
                    "desktop_absent": str(target),
                    "verified_trashed": True,
                    "trash_inode_preserved": (original.st_dev, original.st_ino)
                    == (trashed.st_dev, trashed.st_ino),
                }
            ),
            flush=True,
        )
    finally:
        client.call("session_stop")
    if socket_path.exists() or home.exists():
        raise RuntimeError("The private session did not clean up its socket and home")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", type=Path, required=True)
    parser.add_argument("--socket-dir", type=Path, required=True)
    parser.add_argument("--trash-owned", nargs=2, type=int, metavar=("DEV", "INODE"))
    parser.add_argument(
        "--start-stock-registry",
        action="store_true",
        help="Start the packaged AT-SPI registry explicitly on the verified private bus",
    )
    parser.add_argument("launcher", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    launcher = args.launcher[1:] if args.launcher[:1] == ["--"] else args.launcher
    if not launcher:
        parser.error("pass the MCP launcher after --")
    with subprocess.Popen(
        launcher, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as process:
        client = Client(process)
        try:
            client.request(
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "dolphin-create-trash-check", "version": "1"},
                },
            )
            client.request("notifications/initialized", notify=True)
            run_dolphin(
                client,
                args.desktop.resolve(strict=True),
                args.socket_dir,
                tuple(args.trash_owned) if args.trash_owned else None,
                args.start_stock_registry,
            )
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=4)


if __name__ == "__main__":
    main()
