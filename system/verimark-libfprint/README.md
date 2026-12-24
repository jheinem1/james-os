# VeriMark fingerprint key

Stock libfprint lists the Kensington VeriMark Gen 1 key (USB `06cb:0088`,
model K67977 / K67977WW) as unsupported. JamesOS rebuilds the libfprint release
that the base image ships with the community
[validity-0088 driver](https://github.com/visorcraft/Kensington_VeriMark_06cb-0088)
added. The image replaces `/usr/lib64/libfprint-2.so.2.0.0` and
installs a JamesOS build of the fprintd RPM. Fedora supplies the service
unit, clients, PAM module, policy, typelib and udev rules.

## Why patch fprintd

The driver's synchronous TLS handshake runs a nested GLib main loop in
libgusb. A KDE fingerprint worker can vanish there when the user unlocks by
password. In [fprintd 1.94.5](https://gitlab.freedesktop.org/libfprint/fprintd/-/blob/b54a007ccf58ac0ae074c7151b223f35cbd17306/src/device.c#L953),
the disconnect handler waits for the open callback. The driver must first
return from that same handler to finish opening. Even completion of the USB
transfer or a request to quit the outer loop cannot break the cycle.

`fprintd-claim.patch` defers a matching disconnect during open or close.
The session blocks competing claims and the client watch keeps the daemon
busy until completion. A failed open drops the reservation. An abandoned
successful open starts one asynchronous close. An existing close finishes
normally. Each callback holds a reference to the device. Other operations
retain their existing cancellation behavior. This change applies to all
readers using the daemon. It does not shorten any USB timeout.

## How the build works

- `build.sh` runs in a throwaway `verimark-libfprint` stage of the
  Containerfile. It reads the installed `libfprint` version, clones that tag
  from upstream, adds the driver at the commit pinned in `pin.env`, and builds
  with Fedora's driver set (`-Ddrivers=all`) and hardening flags.
- `register-driver.py` registers the driver in libfprint's meson files as a
  regular driver, so every stock driver is still built.
- The independent `fprintd-artifacts` target verifies pinned Fedora 45 source
  and binary RPMs against their checksums and Fedora signing key. It
  recompiles just the daemon using Fedora's Meson macros. The other files
  come from the signed binary RPM. The package has a JamesOS release and
  provides the Fedora EVR required by the unchanged `fprintd-pam`.
  Review the [Fedora spec](https://src.fedoraproject.org/rpms/fprintd/blob/e72af79b65bfa15c3c20ef07ea6a4feb746e21c9/f/fprintd.spec)
  and upstream disconnect handling before updating either input. Retire
  this patch when Fedora covers the race.
- The build creates a disposable RPM signature for one offline image
  transaction. The installer uses a temporary filesystem keyring and checks
  that system trust did not change. This signature authenticates no publisher.
  Trust comes from review of the inputs and signing the resulting image.
  See [isolated preview and rollback](../../tests/fprintd/preview.md).
- `verify-image.sh` runs in the final stage. It fails the image build if the
  library lacks the driver, was built for a different libfprint
  version-release than the image ships, or has unresolved links. It checks
  the daemon's RPM version-release, executable and patch hashes and immediate
  symbol resolution. Provenance is in
  `/usr/share/james-os/verimark-libfprint/build-info`. See the
  [disposable regression test](../../tests/fprintd/README.md).

Fedora's libfprint package carries no downstream patches, so rebuilding the
upstream tag gives the same library plus this driver. Check the spec again if
Fedora starts patching libfprint.

## Updating the driver

Review the upstream changes, then bump `DRIVER_COMMIT` in `pin.env`. A new
libfprint release in the base image is picked up automatically. If the driver
no longer builds against it, the image build fails instead of shipping a
library without the driver.

## Using the key

PAM already has `pam_fprintd` through authselect's `with-fingerprint` feature,
and Plasma's lock screen uses `kde-fingerprint`. After booting the image:

```bash
fprintd-list "$USER"     # expect "Synaptics/Validity (pre-Prometheus)"
fprintd-enroll "$USER"   # keep the finger off until asked; vary placement over 10 taps
fprintd-verify "$USER"
```

On first use the driver pairs with the key and calibrates the sensor. Its
state lives in `/var/lib/fprint/validity-0088-pairing/` and prints are stored
encrypted. Matching runs on the computer, not the key. An unrecognised finger
always falls back to the password. Treat the key as a convenience on top of a
strong password, not a replacement for one.

Troubleshooting: `journalctl -u fprintd -n 50`, and the
[driver's README](https://github.com/visorcraft/Kensington_VeriMark_06cb-0088#troubleshooting).
