# JamesOS on the Fedora Kinoite 45 x86_64 CI base.
# Rebuild the base image's libfprint with the Kensington VeriMark (06cb:0088)
# driver and fix fprintd cleanup when a claimant disappears during open.
FROM quay.io/fedora/fedora@sha256:c89e8b4ac03fa5db8abc167f1e9cd62448916aaa9cff48fbe389db355bd1d17a AS fprintd-build
COPY system/verimark-libfprint /component
RUN dnf5 install -y --setopt=install_weak_deps=False rpm-build rpm-sign gnupg2 redhat-rpm-config \
    gcc meson ninja-build libfprint-devel polkit-devel systemd-devel gettext glib2-devel \
    cpio git-core binutils patch diffutils && \
    bash /component/build-rpm.sh /out && bash /component/sign-build.sh /out

FROM scratch AS fprintd-artifacts
COPY --from=fprintd-build /out/ /

FROM quay.io/fedora-ostree-desktops/kinoite@sha256:9e3306ee4dcf27dca698cd5b6dbc31ab176718259f8e6763ecaebad403fe9ad1 AS verimark-libfprint
COPY system/verimark-libfprint /tmp/verimark-libfprint
RUN bash /tmp/verimark-libfprint/build.sh /out

# Generate the native client from Fedora's KDE Wayland protocol definitions.
FROM quay.io/fedora-ostree-desktops/kinoite@sha256:9e3306ee4dcf27dca698cd5b6dbc31ab176718259f8e6763ecaebad403fe9ad1 AS kvm-wayland
RUN qt_base="$(rpm -q --qf '%{VERSION}-%{RELEASE}' qt6-qtbase)" && \
    dnf5 install -y --setopt=install_weak_deps=False \
    gcc-c++ pkgconf-pkg-config plasma-wayland-protocols-devel "qt6-qtbase-devel-$qt_base" wayland-devel
COPY system/kvm-wayland /tmp/kvm-wayland
RUN bash /tmp/kvm-wayland/build.sh /out

FROM quay.io/fedora-ostree-desktops/kinoite@sha256:9e3306ee4dcf27dca698cd5b6dbc31ab176718259f8e6763ecaebad403fe9ad1

COPY --from=verimark-libfprint /out/usr/lib64/libfprint-2.so.2.0.0 /usr/lib64/libfprint-2.so.2.0.0
COPY --from=verimark-libfprint /out/usr/share/james-os/verimark-libfprint /usr/share/james-os/verimark-libfprint
RUN --network=none --mount=type=bind,source=system/verimark-libfprint,target=/component \
    --mount=type=bind,from=fprintd-artifacts,target=/rpms \
    bash /component/install-rpm.sh /rpms
COPY system/verimark-libfprint/verify-image.sh /tmp/verimark-libfprint-verify
COPY build.sh /tmp/build.sh
COPY vencord-overlay /tmp/vencord-overlay
ENV GNUPGHOME=/var/tmp/gnupg

# Copy in baked config files
COPY --chmod=0755 system/usr_bin__james-os-brew /usr/bin/james-os-brew
COPY --chmod=0755 system/plasmalogin-fingerprint/password-empty /usr/libexec/james-os-pam-password-empty
COPY system/plasmalogin-fingerprint/apply.py /tmp/plasmalogin-fingerprint-apply.py
COPY --chmod=0755 system/usr_bin__james-os-update-chatgpt /usr/bin/james-os-update-chatgpt
COPY --chmod=0755 system/usr_bin__james-os-check-staged-update /usr/bin/james-os-check-staged-update
COPY --chmod=0755 system/usr_bin__james-os-install-kwin-mcp /usr/bin/james-os-install-kwin-mcp
COPY system/kwin-mcp /usr/share/james-os/kwin-mcp
COPY --chmod=0644 system/usr_share_applications__io.github.jheinem1.KWinMCP.desktop /usr/share/applications/io.github.jheinem1.KWinMCP.desktop
COPY --chmod=0755 system/usr_bin__james-os-install-piper /usr/bin/james-os-install-piper
COPY --chmod=0755 system/usr_bin__james-os-install-piper-gtk /usr/bin/james-os-install-piper-gtk
COPY system/piper-g600 /usr/share/james-os/piper-g600
COPY system/piper-kirigami /usr/share/james-os/piper-kirigami
COPY --chmod=0644 system/etc__hostname /etc/hostname
COPY --chmod=0644 system/etc__kvm-display-recover.env /etc/kvm-display-recover.env
COPY --chmod=0644 system/etc__vencord-kde-idle-sync.env /etc/vencord-kde-idle-sync.env
COPY --chmod=0755 system/usr_bin__discord_encoder.py /usr/bin/discord_encoder.py
COPY --chmod=0755 system/usr_bin__dolphin_discord_encode.py /usr/bin/dolphin_discord_encode.py
COPY --chmod=0755 system/usr_bin__kvm-display-recover /usr/bin/kvm-display-recover
COPY --from=kvm-wayland --chmod=0755 /out/james-os-kvm-wayland /usr/libexec/james-os-kvm-wayland
COPY --chmod=0755 system/usr_libexec__james-os-kvm-mode-pulse /usr/libexec/james-os-kvm-mode-pulse
COPY --chmod=0644 system/kvm-wayland/hotplug.py /usr/libexec/james-os-kvm-hotplug.py
COPY --chmod=0755 system/usr_bin__kde-discord-idle-sync.py /usr/bin/kde-discord-idle-sync.py
COPY --chmod=0755 system/usr_bin__patch-discord-vencord-asar.mjs /usr/bin/patch-discord-vencord-asar.mjs
COPY --chmod=0644 system/usr_lib_systemd_user__kvm-display-recover.service /usr/lib/systemd/user/kvm-display-recover.service
COPY --chmod=0644 system/usr_lib_systemd_user_kvm-focus-daemon.service.d__50-james-os-replacement.conf /usr/lib/systemd/user/kvm-focus-daemon.service.d/50-james-os-replacement.conf
COPY --chmod=0644 system/usr_lib_systemd_user__kde-discord-idle-sync.service /usr/lib/systemd/user/kde-discord-idle-sync.service
COPY --chmod=0644 system/usr_share_applications__discord-h264-encode.desktop /usr/share/applications/discord-h264-encode.desktop
# Optional Periphery preview. install_preview.py installs it outside every KWin
# and Qt plugin path, or omits it when KWin, Qt, Gamescope or Python differ.
COPY system/periphery-preview/periphery-preview-6.8.4-1.fc45.tar.gz system/periphery-preview/install_preview.py \
     system/periphery-preview/LICENSE /tmp/periphery-preview/
COPY system/usr_bin__james-os-periphery-preview /tmp/periphery-preview/wrapper

COPY system/kinoite/install-packages.sh system/kinoite/packages system/kinoite/verify-image.sh /tmp/kinoite/
COPY --chmod=0755 system/kinoite/rollback /usr/libexec/james-os-rollback
COPY --chmod=0755 system/kinoite/document-portal-health.py /usr/libexec/james-os-document-portal-health
COPY --chmod=0644 system/kinoite/document-portal-health.service /usr/lib/systemd/user/document-portal-health.service
COPY --chmod=0644 system/kinoite/document-portal-health.timer /usr/lib/systemd/user/document-portal-health.timer
COPY --chmod=0644 system/kinoite/system-update.desktop /usr/share/applications/system-update.desktop
COPY --chmod=0644 system/kinoite/system-rollback.desktop /usr/share/applications/system-rollback.desktop

# auto: include when compatible, omit on runtime drift. require: fail unless
# included. omit: never include. Integrity errors always fail.
ARG PERIPHERY_PREVIEW=auto
RUN mkdir -p "$GNUPGHOME" /var/lib/alternatives && chmod 700 "$GNUPGHOME" && \
    bash /tmp/build.sh && \
    python3 /tmp/plasmalogin-fingerprint-apply.py /usr/lib/pam.d/plasmalogin && \
    python3 -I /tmp/periphery-preview/install_preview.py "$PERIPHERY_PREVIEW" /tmp/periphery-preview && \
    timeout --kill-after=5s 45s bash /usr/share/james-os/piper-kirigami/verify-image.sh && \
    timeout --kill-after=5s 45s bash /tmp/verimark-libfprint-verify && \
    bash /tmp/kinoite/verify-image.sh && \
    rm -rf /run/dnf /run/setrans /var/cache/dnf /var/cache/libdnf5 \
        /var/cache/ldconfig/aux-cache /var/cache/swcatalog/cache /var/lib/dnf/repos /var/log/dnf5.log* "$GNUPGHOME" && \
    find /tmp -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + && \
    bootc container lint

ARG JAMES_OS_VERSION=45.20261230.1
LABEL containers.bootc="1" \
      org.opencontainers.image.version="${JAMES_OS_VERSION}" \
      org.opencontainers.image.source="https://github.com/jheinem1/james-os"
