# Document portal reliability

JamesOS 45.20261219.1 retained the pinned Kinoite base's
`xdg-desktop-portal-1.22.1-2.fc45`; the candidate build log records that RPM
as already installed. An active document portal with a missing runtime FUSE
mount can leave Flatpak applications unable to launch. The upstream 1.22.2
release includes document portal mount lifecycle fixes; this does not prove
that every observed missing mount has the same cause.

The image explicitly upgrades the Fedora portal RPM and checks that the
resolved package is from Fedora and is at least 1.22.2. This is prevention
through the supported package stream, not a locally patched portal.

A graphical-session user timer checks service state and the exact document
mount in the kernel's mount table. It reports a missing mount only after two
separated observations with the portal and graphical session active. The
check is read-only, does not start inactive portals, and never traverses
exported documents or changes permissions. The journal message identifies
an actionable fault. It deliberately does not restart the portal: a missing
mount in the host namespace does not prove there are no existing clients or
open documents. If the upstream update does not prevent recurrences, review
those logs and qualify a safe recovery policy before adding automated restarts.

Before promotion, verify the resolved portal RPM in the signed candidate;
ordinary Flatpak launch and document selection in a disposable Plasma login;
healthy, inactive and ambiguous observations; timer termination upon logout;
and the existing Discover upgrade/rollback gates. The Mac-hosted unit checks
cover the detection decision, not the Fedora graphical-session runtime.

Upstream: https://github.com/flatpak/xdg-desktop-portal/releases
Fedora: https://packages.fedoraproject.org/pkgs/xdg-desktop-portal/xdg-desktop-portal/index.html
