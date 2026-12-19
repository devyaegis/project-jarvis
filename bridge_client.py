#!/usr/bin/env python3
"""bridge - ask the PC (through jarvis-bridge) to run one named action.

  bridge ping
  bridge system_report
  bridge service_control action=restart name=bluetooth

Used inside the Jarvis container. Only the actions the bridge allows will work.
"""
import json
import os
import socket
import sys
from pathlib import Path

SOCKET = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "jarvis" / "bridge.sock"


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return
    action, args = sys.argv[1], {}
    for pair in sys.argv[2:]:
        key, sep, val = pair.partition("=")
        if not sep:
            sys.exit(f"bridge: arguments look like key=value (got {pair!r})")
        args[key] = val
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(600)  # long enough for a confirmation dialog + a slow command
        s.connect(str(SOCKET))
        s.sendall((json.dumps({"action": action, "args": args}) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        resp = json.loads(data)
    except (FileNotFoundError, ConnectionRefusedError):
        sys.exit("The PC bridge isn't running. On the PC run: systemctl --user restart jarvis-bridge")
    except (OSError, ValueError) as e:
        sys.exit(f"bridge: {e}")
    print(resp.get("output", ""))
    sys.exit(0 if resp.get("ok") else 1)


if __name__ == "__main__":
    main()
