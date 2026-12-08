"""Use the disposable guest's QMP socket for KVM proof and password entry."""

import json
import socket
import sys
import time


with socket.socket(socket.AF_UNIX) as sock:
    sock.settimeout(8)
    sock.connect(sys.argv[1])
    channel = sock.makefile("rwb", buffering=0)
    json.loads(channel.readline())

    def call(command, arguments=None):
        channel.write(json.dumps({"execute": command, "arguments": arguments or {}}).encode() + b"\n")
        while True:
            reply = json.loads(channel.readline())
            if "error" in reply:
                raise RuntimeError(reply["error"])
            if "return" in reply:
                return reply["return"]

    call("qmp_capabilities")
    if sys.argv[2] == "kvm":
        result = call("query-kvm")
        print(result)
        if not result.get("enabled"):
            raise SystemExit("KVM acceleration is required")
    elif sys.argv[2] == "login":
        for char in sys.stdin.read().strip():
            call("send-key", {"keys": [{"type": "qcode", "data": char}], "hold-time": 45})
            time.sleep(0.075)
        call("send-key", {"keys": [{"type": "qcode", "data": "ret"}]})
    else:
        raise SystemExit("Unknown QMP operation")
