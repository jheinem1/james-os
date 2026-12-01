#!/usr/bin/env python3
"""Register the validity-0088 driver in a libfprint source tree's meson files.

The driver ships only C sources; libfprint needs it listed in two meson
dictionaries. It is added as a regular (non-optional) driver, so the
``-Ddrivers=all`` build Fedora uses includes it next to every stock driver.
"""
import re
import sys
from pathlib import Path

DRIVER_KEY = 'validity_0088'
DRIVER_DIR = 'validity-0088'


def register(source: Path) -> int:
    driver_dir = source / 'libfprint/drivers' / DRIVER_DIR
    sources = sorted(path.name for path in driver_dir.glob('*.c'))
    if not sources:
        raise SystemExit(f'no driver sources in {driver_dir}')

    inner = source / 'libfprint/meson.build'
    text = inner.read_text()
    if f"'{DRIVER_KEY}'" in text:
        raise SystemExit(f'{inner}: {DRIVER_KEY} is already registered')
    match = re.search(r'^driver_sources = \{\n', text, re.M)
    if not match:
        raise SystemExit(f'{inner}: driver_sources dictionary not found')
    entry = f"    '{DRIVER_KEY}' : files(\n" + ''.join(
        f"        'drivers/{DRIVER_DIR}/{name}',\n" for name in sources) + '    ),\n'
    inner.write_text(text[:match.end()] + entry + text[match.end():])

    outer = source / 'meson.build'
    text = outer.read_text()
    if f"'{DRIVER_KEY}'" in text:
        raise SystemExit(f'{outer}: {DRIVER_KEY} is already registered')
    match = re.search(r'^drivers_info = \{\n', text, re.M)
    if not match:
        raise SystemExit(f'{outer}: drivers_info dictionary not found (libfprint < 1.94.100?)')
    entry = f"    '{DRIVER_KEY}': {{ 'helper': ['openssl'] }},\n"
    outer.write_text(text[:match.end()] + entry + text[match.end():])
    return len(sources)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit('usage: register-driver.py LIBFPRINT_SOURCE_DIR')
    count = register(Path(sys.argv[1]))
    print(f'registered {DRIVER_KEY} with {count} sources')


if __name__ == '__main__':
    main()
