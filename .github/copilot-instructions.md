# JamesOS repository guidance

JamesOS builds an x86_64 Fedora Kinoite bootable image. The
[base and migration design](../docs/kinoite-45.md) and
[qualification record](../docs/kinoite-45-qualification.md) document the
distribution inputs and the Boat.dev results.

- `Containerfile` pins the Kinoite base and installs the shared application
  and desktop integrations.
- `system/kinoite/packages` and `system/kinoite/install-packages.sh` define
  the native RPM additions, repository selection and optional KDE apps.
- `build.sh` configures the JamesOS desktop integrations. Changes to the
  immutable deployment belong in the build. Boot-time groups and links
  use systemd sysusers and tmpfiles.
- `system/kinoite/verify-image.sh` checks package closure, multilib,
  native desktop dependencies, Discover backends and the encoder.
- Discover and rpm-ostree handle atomic updates. Check both activation on
  restart and rollback in the guest when changing the update path.
- Use a disposable Boat.dev VM for migration builds and runtime tests.
  Build the OCI locally to that sandbox and use a private test fixture
  for guest updates. A production publication workflow requires its own
  provenance and signing review.
