#!/usr/bin/env python3
"""Offer the fingerprint reader at the Plasma Login Manager prompt.

Inserts two auth lines in front of ``auth substack password-auth``:

* pam_exec runs ``james-os-pam-password-empty``. A typed password makes it
  fail, which jumps over pam_fprintd straight to the unchanged password-auth
  stack (pam_unix reuses the password already collected, no second prompt).
* An empty password (pressing Enter) reaches pam_fprintd. A matching finger
  completes authentication; anything else fails the attempt so the user can
  type the password instead.

The stock lock screen already uses fingerprints through ``kde-fingerprint``.
"""
import re
import sys
from pathlib import Path

HELPER = '/usr/libexec/james-os-pam-password-empty'
MARKER = '# james-os: an empty password offers the fingerprint reader'
LINES = (
    MARKER + '\n'
    f'auth        [success=ok default=1]      pam_exec.so quiet expose_authtok {HELPER}\n'
    'auth        [success=done default=die]  pam_fprintd.so\n'
)
ANCHOR = re.compile(r'^auth\s+substack\s+password-auth\s*$', re.M)


def apply(text: str, helper: str = HELPER) -> str:
    if MARKER in text:
        raise SystemExit('plasmalogin PAM stack is already patched')
    anchors = list(ANCHOR.finditer(text))
    if len(anchors) != 1:
        raise SystemExit(f'expected one "auth substack password-auth" line, found {len(anchors)}')
    if re.search(r'^auth\b.*pam_fprintd', text, re.M):
        raise SystemExit('plasmalogin PAM stack already uses pam_fprintd')
    start = anchors[0].start()
    return text[:start] + LINES.replace(HELPER, helper) + text[start:]


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit('usage: apply.py PAM_FILE')
    path = Path(sys.argv[1])
    path.write_text(apply(path.read_text()))
    print(f'{path}: empty password offers the fingerprint reader')


if __name__ == '__main__':
    main()
