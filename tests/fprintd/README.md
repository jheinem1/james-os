# Disconnect during a reader open

Use a disposable Fedora 45 Boat VM with systemd, the image's fingerprint
packages and no physical readers or personal data. The control deliberately
wedges the stock daemon. Never install the test hook on a workstation or in
the shipped image.

## Service regression

Build the VeriMark stage and use its library for both runs. Start with the
Fedora daemon, then repeat with the daemon from the same stage. Keep the RPM
service unit and system bus. Mount this checkout at `/qa` read-only. Compile
the hook in the builder and expose its output at `/qa/nested-loop.so` in
the test instance.

```sh
gcc -Wall -Werror -fPIC -shared -o nested-loop.so tests/fprintd/nested-loop.c \
    $(pkg-config --cflags --libs gio-unix-2.0) -ldl
```

Use this runtime-only service drop-in inside the disposable instance.

```ini
[Service]
RuntimeDirectory=claim-test
Environment=FP_VIRTUAL_DEVICE=/run/claim-test/socket
Environment=FP_VIRTUAL_DEVICE_HOT_SECONDS=0
Environment=G_MESSAGES_DEBUG=all
Environment=G_DEBUG=fatal-criticals
Environment=LD_PRELOAD=/qa/nested-loop.so
```

After systemd has loaded the drop-in, start fprintd and run
`timeout 30 python3 /qa/tests/fprintd/claim.py` as root with PyGObject.
The test checks the virtual reader's name before claiming. The hook pauses
inside the virtual listener's actual open or close. It dispatches the same
main context as the daemon and can inject an I/O timeout. It neither mocks
the D-Bus owner watch nor supplies a claim result.

- A second connection must get AlreadyInUse while the first operation is
  pending. Cancelling the client's wait alone preserves its D-Bus ownership.
- With stock fprintd, the disconnect case leaves `completed` and `pending`
  in the runtime directory. The nested loop never writes `returned`.
- With the fix, check all five cases and repeat without restarting. Each
  case must allow a fresh claim and release. Check for unexpected criticals,
  PID changes, failure to exit on idle and failure to stop on SIGTERM.

## KDE check

In the same disposable instance, use a temporary account on an active logind
seat and an isolated display. Feed the virtual reader five identical
`SCAN boat` commands over separate Unix socket connections during synthetic
setup. This virtual driver compares strings. No fingerprint images are needed.

Run the packaged `kscreenlocker_greet --testing` as that user. On the plain
Kinoite base, use Fedora's pam_wrapper in the greeter process tree with a
private service directory containing copies of `kde`, `kde-fingerprint`,
`password-auth`, `postlogin` and `other`. Supply `fingerprint-auth` from
`authselect test local with-fingerprint -f` without its heading. This
exercises the packaged modules without editing system authentication files.

1. Write exactly `open` without a newline to `/run/claim-test/hold`. Start
   authentication, wait for `pending` and correlate the Claim sender with
   the fingerprint worker using the system bus.
2. Unlock by password while the claim is pending. Once the worker exits,
   remove `hold`. Check that the loop returns and the reader closes.
3. Start another greeter on the same daemon. Check for the prompt and send
   `SCAN boat` to verify. Repeat with a different string, check the greeter
   remains locked and unlock by password. Check a subsequent CLI verification.

## Boat results on 2026-12-13

The build and systemd test containers ran on the Containerfile's Kinoite
base `7b8ac1f13900` in a disposable Boat VM. The builder used fprintd
`1.94.5-6.fc45`, libfprint `1.94.100-1.fc45` and driver `4929952f1c3c`.
The greeter was kscreenlocker `6.8.4-1.fc45` under Xvfb. The rebuilt library
and the affected installation had identical executable text. Relinking with
symbols mapped return addresses `0x677c6` and `0xc28f6` to `validity_open`
and [validity_run_tls_handshake at line 1253](https://github.com/visorcraft/Kensington_VeriMark_06cb-0088/blob/4929952f1c3c50586ddf99502c903de88c64694e/drivers/validity-0088/validity-handshake.c#L1253).

| Check | Observation |
| --- | --- |
| Fedora daemon, direct and KDE controls | Both wedged and reached systemd's 45 s SIGABRT timeout. The KDE control used the rebuilt library and returned AlreadyInUse on the next verification. |
| Patched daemon under systemd | 10 rounds of 5 cases passed on one PID. Idle exit after 30 s. Stop during abandoned open exited successfully once I/O completed. D-Bus reactivation and verification passed. |
| KDE password during open | Two runs unlocked, terminated the worker and closed the reader. The following greeter prompted and unlocked with a synthetic match on the same daemon each time. Service stops took 21 and 20 ms. |
| KDE mismatch | No unlock on mismatch. Password fallback and subsequent CLI match passed. |

The packaged PAM module, KDE service definitions and fprintd unit were
unchanged. This covers the service and test-mode greeter. A full image boot,
Wayland session lock, real USB timing and suspend/resume remain separate.
After approval, use a rollback-capable deployment and existing enrollment.
Repeat quick password unlocks during reader startup, immediate relocks,
normal fingerprint verification, mismatch and password fallback, and
suspend/wake. Check idle exit, reactivation and clean stop without a reset
or re-enrollment.

## Distinguishing contention from a stuck open

A lit reader can belong to another authentication request. Check the sender
of `VerifyStart` against the system bus while the client is alive. A rejected
`Claim` alone does not identify the owner. Check the service that received
the match, the close callback and whether a new client can verify on the
same daemon.

In a second disposable Boat VM on 2026-12-13, we used the same Kinoite base,
the rebuilt library and the virtual scanner without the nested-loop hook.
The KDE greeter and KDE PolicyKit agent ran on separate Xvfb displays in
one active logind session. To exercise the packaged PolicyKit helper, the
session had private, read-only mounts of the Fedora authselect test output
for `system-auth` and `fingerprint-auth` with fingerprint support enabled.
The substantive lines matched the affected system. No system authentication
files were edited.

For a reproducible second requester, use an unprivileged test administrator
and an unavailable TuneD service in the disposable instance only. Replace
the service command there with `/usr/bin/false` to prevent actual tuning.
Clear the test user's temporary authorizations between cases.
`tuned-adm profile powersave` in TuneD 2.29.0 falls back to a service
restart when it cannot reach TuneD. Confirm the PolicyKit request for
`org.freedesktop.systemd1.manage-units`, unit `tuned.service`, verb `restart`.
Wait for the first client's `VerifyStart` before starting the other client.
Check the visible greeter after at least two seconds, then send one synthetic
match or cancel the PolicyKit dialog.

| Order | Observed result |
| --- | --- |
| KDE alone, stock and patched fprintd | Fingerprint hint visible. Match unlocked KDE. |
| PolicyKit first, stock and patched | KDE received AlreadyInUse and showed only the password field. A match authorized the restart request. KDE stayed locked through a separate successful CLI verification and unlocked by password. |
| KDE first, patched | PolicyKit was denied the claim. A match unlocked KDE only. The pending PolicyKit dialog was cancelled. |
| PolicyKit first, then cancelled, patched | Close completed. Password unlocked KDE. The next greeter showed the hint and unlocked by fingerprint on the same daemon. The daemon exited normally after the virtual device cooled and the idle interval elapsed. |

There is a same-lock limitation in KDE 6.8.4. A failed claim returns
`PAM_AUTHINFO_UNAVAIL`. The [worker](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/greeter/worker/main.cpp#L322)
marks a fingerprint failure within 250 ms unavailable. The
[greeter](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/greeter/pamauthenticators.cpp#L90)
skips that worker on subsequent attempts. After release the same greeter
still showed no hint and made no new claim. A fresh greeter recovered.
Keep reader ownership exclusive even in this case.

In plasma-desktop 6.8.4, [MainBlock.qml](https://invent.kde.org/plasma/plasma-desktop/-/blob/v6.8.4/desktoppackage/contents/lockscreen/MainBlock.qml#L133)
shows “(or scan your fingerprint on the reader)” based on
`authenticatorTypes`. The greeter assumes availability after two seconds
unless it has learned otherwise. The separate
[LockScreenUi.qml](https://invent.kde.org/plasma/plasma-desktop/-/blob/v6.8.4/desktoppackage/contents/lockscreen/LockScreenUi.qml#L294)
warning about `onPamTimeoutChanged` concerns queued password submissions.
The shipped greeter exposes `inPasswordDelayChanged` instead. The warning
also appeared on successful fingerprint unlocks.
