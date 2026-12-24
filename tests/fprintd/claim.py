"""Run only inside the disposable virtual-reader service fixture (see README)."""
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gi.repository import Gio, GLib

ROOT = Path('/run/claim-test')
NAME = 'net.reactivated.Fprint'
FLAGS = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
         Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)


def connect():
    address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None)
    return Gio.DBusConnection.new_for_address_sync(address, FLAGS, None, None)


def call(bus, method, cancellable=None):
    args = GLib.Variant('(s)', ('',)) if method == 'Claim' else None
    return bus.call_sync(NAME, device, NAME + '.Device', method, args, None,
                         Gio.DBusCallFlags.NONE, 3000, cancellable)


def wait_for(marker):
    end = time.monotonic() + 3
    while not (ROOT / marker).exists():
        if time.monotonic() >= end:
            raise TimeoutError(marker)
        time.sleep(0.01)


def busy(bus):
    try:
        call(bus, 'Claim')
    except GLib.Error as error:
        if Gio.DBusError.get_remote_error(error) != NAME + '.Error.AlreadyInUse':
            raise
    else:
        raise AssertionError('second owner accepted')


def exercise(operation, outcome):
    owner = connect()
    if operation == 'close':
        call(owner, 'Claim')
    for marker in ['closed', 'completed', 'returned', 'pending', 'timeout']:
        (ROOT / marker).unlink(missing_ok=True)
    if 'timeout' in outcome:
        (ROOT / 'timeout').touch()
    hold = ROOT / 'hold'
    hold.write_text(operation)
    cancel = Gio.Cancellable()
    with ThreadPoolExecutor(1) as worker:
        pending = worker.submit(call, owner, 'Claim' if operation == 'open' else 'Release', cancel)
        try:
            wait_for('pending')
            assert not pending.done()
            busy(other)
            if outcome == 'cancel':
                cancel.cancel()
                try:
                    pending.result()
                except GLib.Error as error:
                    assert error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED)
                else:
                    raise AssertionError('local cancellation did not cancel the call')
                # Cancelling a local wait does not revoke the unique bus name.
                busy(other)
            if outcome != 'connected-timeout':
                owner.close_sync(None)
                busy(other)
        finally:
            hold.unlink()
        wait_for('completed')
        wait_for('returned')
        if outcome == 'connected-timeout':
            try:
                pending.result()
            except GLib.Error as error:
                assert Gio.DBusError.get_remote_error(error) == NAME + '.Error.Internal'
                assert 'synthetic open timeout' in str(error)
            else:
                raise AssertionError('failed open reported success')
            owner.close_sync(None)
    if 'timeout' not in outcome:
        wait_for('closed')
    # Retry only a genuinely busy device while its asynchronous callback runs.
    end = time.monotonic() + 3
    while True:
        try:
            call(other, 'Claim')
            break
        except GLib.Error as error:
            if (Gio.DBusError.get_remote_error(error) != NAME + '.Error.AlreadyInUse'
                    or time.monotonic() >= end):
                raise
            time.sleep(0.01)
    if 'timeout' in outcome:
        assert not (ROOT / 'closed').exists(), 'close after failed open'
    call(other, 'Release')
    print('PASS', operation, outcome, 'and subsequent Claim/Release', flush=True)


if __name__ == '__main__':
    assert ROOT.is_dir() and not (ROOT / 'hold').exists()
    other = connect()
    device, = other.call_sync(NAME, '/net/reactivated/Fprint/Manager', NAME + '.Manager',
                              'GetDefaultDevice', None, None, 0, 3000, None).unpack()
    prop, = other.call_sync(NAME, device, 'org.freedesktop.DBus.Properties', 'Get',
                            GLib.Variant('(ss)', (NAME + '.Device', 'name')),
                            None, 0, 3000, None).unpack()
    assert prop == 'Virtual device for debugging', prop
    for case in ['disconnect', 'cancel', 'disconnect-timeout', 'connected-timeout']:
        exercise('open', case)
    exercise('close', 'disconnect')
    # A rejected requester disappearing must never retire the real owner.
    call(other, 'Claim')
    rejected = connect()
    busy(rejected)
    rejected.close_sync(None)
    witness = connect()
    busy(witness)
    call(other, 'Release')
    call(witness, 'Claim')
    call(witness, 'Release')
    witness.close_sync(None)
    print('PASS rejected client vanished, legitimate owner retained exclusive claim')
    other.close_sync(None)
