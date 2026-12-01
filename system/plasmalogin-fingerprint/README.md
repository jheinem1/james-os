# Plasma login fingerprint

Plasma's lock screen already accepts fingerprints through the `kde-fingerprint`
PAM service. Plasma Login Manager does not: its `plasmalogin` stack only uses
`password-auth`, which has no `pam_fprintd`, and its greeter has no fingerprint
prompt (upstream: [KDE bug 506025](https://bugs.kde.org/show_bug.cgi?id=506025)).

At image build time, `apply.py` inserts two lines into
`/usr/lib/pam.d/plasmalogin`, directly before `auth substack password-auth`:

```
auth  [success=ok default=1]      pam_exec.so quiet expose_authtok /usr/libexec/james-os-pam-password-empty
auth  [success=done default=die]  pam_fprintd.so
```

- **Typed password:** the helper fails, `default=1` skips `pam_fprintd`, and
  the unchanged `password-auth` stack checks the password. `pam_unix` reuses
  the password `pam_exec` collected, so there is no second prompt.
- **Empty password (press Enter):** the helper succeeds, and `pam_fprintd`
  waits for a finger. A match logs in; no reader, no enrolled finger, a
  timeout or too many failed scans fail the attempt, so type the password.

This avoids the usual trap of putting `pam_fprintd` in front of the password,
where the greeter waits for a finger even after a correct password.

The build fails if the stock file no longer has exactly one
`auth substack password-auth` line, or already uses `pam_fprintd`. A local
`/etc/pam.d/plasmalogin` takes precedence over this file.

## Limits

- The greeter shows no fingerprint hint before you press Enter. Whether it
  shows pam_fprintd's "place your finger" message afterwards depends on the
  greeter version.
- A fingerprint login has no password, so KWallet and other keyrings stay
  locked until you unlock them with the password.
- Enroll fingers with System Settings → Users or `fprintd-enroll`.
