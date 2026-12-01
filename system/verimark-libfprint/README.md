# VeriMark fingerprint key

Stock libfprint lists the Kensington VeriMark Gen 1 key (USB `06cb:0088`,
model K67977 / K67977WW) as unsupported. JamesOS rebuilds the libfprint release
that the base image ships with the community
[validity-0088 driver](https://github.com/visorcraft/Kensington_VeriMark_06cb-0088)
added, and swaps in only `/usr/lib64/libfprint-2.so.2.0.0`. fprintd, PAM, the
typelib and the udev rules stay as the RPMs installed them.

## How the build works

- `build.sh` runs in a throwaway `verimark-libfprint` stage of the
  Containerfile. It reads the installed `libfprint` version, clones that tag
  from upstream, adds the driver at the commit pinned in `pin.env`, and builds
  with Fedora's driver set (`-Ddrivers=all`) and hardening flags.
- `register-driver.py` registers the driver in libfprint's meson files as a
  regular driver, so every stock driver is still built.
- `verify-image.sh` runs in the final stage. It fails the image build if the
  library lacks the driver, was built for a different libfprint
  version-release than the image ships, or has unresolved links. Provenance is
  written to `/usr/share/james-os/verimark-libfprint/build-info`.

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
