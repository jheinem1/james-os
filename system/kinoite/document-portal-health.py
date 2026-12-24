#!/usr/bin/python3
"""Report a missing document-portal mount without touching its contents."""
import os
from pathlib import Path
import subprocess
import time


MISSING = 'missing'
HEALTHY = 'healthy'
UNKNOWN = 'unknown'


def mount_health(mountinfo: str, uid: int) -> str:
    target = f'/run/user/{uid}/doc'
    matches = []
    for entry in mountinfo.rstrip('\n').split('\n'):
        try:
            lhs, rhs = entry.split(' - ', 1)
            # Optional propagation fields may sit between options and " - ".
            mount_id, parent, device, root, mountpoint, options, *_ = lhs.split(' ')
            filesystem, source, super_options = rhs.split(' ')
            if not (mount_id.isdecimal() and parent.isdecimal() and ':' in device
                    and root.startswith('/') and mountpoint.startswith('/')
                    and options and filesystem and source and super_options):
                return UNKNOWN
        except (ValueError, IndexError):
            return UNKNOWN
        if mountpoint == target:
            matches.append(filesystem)
    if not mountinfo.strip():
        return UNKNOWN
    if not matches:
        return MISSING
    return HEALTHY if matches == ['fuse.portal'] else UNKNOWN


def active(unit: str) -> bool:
    try:
        state = subprocess.run(
            ['/usr/bin/systemctl', '--user', 'show', '--property=ActiveState', '--value', unit],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return state == 'active'


def probe() -> str:
    uid = os.getuid()
    if uid == 0 or not active('graphical-session.target') or not active('xdg-document-portal.service'):
        return UNKNOWN
    try:
        return mount_health(Path('/proc/self/mountinfo').read_text(errors='surrogateescape'), uid)
    except OSError:
        return UNKNOWN


def main() -> None:
    if probe() != MISSING:
        return
    # Missing across two observations, not an ordinary mount startup race.
    time.sleep(10)
    if probe() == MISSING:
        print('Document portal is active but its FUSE mount is absent. '
              'Flatpak launches may fail. Recovery deferred to avoid interrupting open documents.',
              flush=True)


if __name__ == '__main__':
    main()
