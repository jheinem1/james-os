"""Provenance marker for disposable Periphery session buses.

Only launchers that have just created and verified a different private bus may
call establish_private_bus_marker. Effects and demo apps are readers only.
"""
import os
from pathlib import Path
import stat

MARKER = '.periphery-private-bus'
MAX_ADDRESS_BYTES = 8192


def _runtime_fd(runtime):
    path = Path(runtime)
    if path.parent != Path('/tmp') or not path.name.startswith('periphery-native-'):
        raise RuntimeError('Not a private Periphery runtime directory')
    fd = os.open(str(path), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    details = os.fstat(fd)
    if (not stat.S_ISDIR(details.st_mode) or details.st_uid != os.geteuid()
            or stat.S_IMODE(details.st_mode) != 0o700):
        os.close(fd)
        raise RuntimeError('Private runtime must be owned by this user with mode 0700')
    return fd


def _address_bytes(address):
    data = address.encode('utf-8')
    if not address.startswith('unix:') or not 0 < len(data) <= MAX_ADDRESS_BYTES:
        raise RuntimeError('An explicit private Unix session bus address is required')
    return data


def _read_marker(directory_fd):
    fd = os.open(MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                 dir_fd=directory_fd)
    try:
        details = os.fstat(fd)
        if (not stat.S_ISREG(details.st_mode) or details.st_uid != os.geteuid()
                or stat.S_IMODE(details.st_mode) != 0o600 or details.st_nlink != 1
                or not 0 < details.st_size <= MAX_ADDRESS_BYTES):
            raise RuntimeError('Private bus marker must be an owned regular 0600 file')
        data = os.read(fd, MAX_ADDRESS_BYTES + 1)
        if len(data) > MAX_ADDRESS_BYTES:
            raise RuntimeError('Invalid private bus marker size')
        return data
    finally:
        os.close(fd)


def establish_private_bus_marker(runtime, address, *, forbidden_addresses=()):
    """Called only after creating a bus, never to bless an inherited address."""
    if address in forbidden_addresses:
        raise RuntimeError('The purported private bus matches an inherited parent bus')
    data = _address_bytes(address)
    directory_fd = _runtime_fd(runtime)
    try:
        try:
            fd = os.open(MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=directory_fd)
        except FileExistsError:
            if _read_marker(directory_fd) != data:
                raise RuntimeError('A different private bus is already recorded for this runtime')
            return
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'wb', closefd=False) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        os.close(directory_fd)


def require_private_bus_environment():
    """Validate provenance before importing/initializing a session-bus client."""
    if os.environ.get('PERIPHERY_NATIVE_TEST') != '1':
        raise RuntimeError('Private native test flag is missing')
    address = os.environ.get('DBUS_SESSION_BUS_ADDRESS', '')
    expected = _address_bytes(address)
    directory_fd = _runtime_fd(os.environ.get('XDG_RUNTIME_DIR', ''))
    try:
        if _read_marker(directory_fd) != expected:
            raise RuntimeError('Session bus does not match the verified private bus marker')
    finally:
        os.close(directory_fd)
    return address
