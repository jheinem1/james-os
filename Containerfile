# JamesOS on the Fedora Kinoite 45 x86_64 CI base.
# Rebuild the base image's libfprint with the Kensington VeriMark (06cb:0088)
# driver; build dependencies stay in this throwaway stage.
FROM quay.io/fedora-ostree-desktops/kinoite@sha256:7b8ac1f1390044b38c8e4abd9cb01f467bc8b794d0d06a232d427274ab460013 AS verimark-libfprint
COPY system/verimark-libfprint /tmp/verimark-libfprint
RUN bash /tmp/verimark-libfprint/build.sh /out

# Rebuild the default-off Periphery preview from source with the exact
# Fedora 45 toolchain qualified against KWin 6.8.4-1.fc45. The builder
# fails unless the module and archive match the qualified bytes.
FROM registry.fedoraproject.org/fedora:45@sha256:fb43adac0dba253d719715aa2fe34f7067c2cc90e6d259066f48a50849f28d6f AS periphery-preview
COPY system/periphery-preview/source /opt/periphery-source
COPY system/periphery-preview/build-preview.sh /opt/periphery-build-preview.sh
RUN bash /opt/periphery-build-preview.sh /opt/periphery-source /out

FROM quay.io/fedora-ostree-desktops/kinoite@sha256:7b8ac1f1390044b38c8e4abd9cb01f467bc8b794d0d06a232d427274ab460013

COPY --from=verimark-libfprint /out/usr/lib64/libfprint-2.so.2.0.0 /usr/lib64/libfprint-2.so.2.0.0
COPY --from=verimark-libfprint /out/usr/share/james-os/verimark-libfprint /usr/share/james-os/verimark-libfprint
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
COPY --chmod=0755 system/usr_bin__kde-discord-idle-sync.py /usr/bin/kde-discord-idle-sync.py
COPY --chmod=0755 system/usr_bin__patch-discord-vencord-asar.mjs /usr/bin/patch-discord-vencord-asar.mjs
COPY --chmod=0644 system/usr_lib_systemd_user__kvm-display-recover.service /usr/lib/systemd/user/kvm-display-recover.service
COPY --chmod=0644 system/usr_lib_systemd_user_kvm-focus-daemon.service.d__50-james-os-replacement.conf /usr/lib/systemd/user/kvm-focus-daemon.service.d/50-james-os-replacement.conf
COPY --chmod=0644 system/usr_lib_systemd_user__kde-discord-idle-sync.service /usr/lib/systemd/user/kde-discord-idle-sync.service
COPY --chmod=0644 system/usr_share_applications__discord-h264-encode.desktop /usr/share/applications/discord-h264-encode.desktop
# Isolated preview files only. They are outside every KWin and Qt plugin path.
COPY --from=periphery-preview /out /usr/libexec/james-os/periphery-preview
COPY --chmod=0644 system/periphery-preview/LICENSE /usr/share/licenses/james-os-periphery-preview/LICENSE
COPY --chmod=0755 system/usr_bin__james-os-periphery-preview /usr/bin/james-os-periphery-preview

COPY system/kinoite/install-packages.sh system/kinoite/packages system/kinoite/verify-image.sh /tmp/kinoite/
COPY --chmod=0755 system/kinoite/rollback /usr/libexec/james-os-rollback
COPY --chmod=0644 system/kinoite/system-update.desktop /usr/share/applications/system-update.desktop
COPY --chmod=0644 system/kinoite/system-rollback.desktop /usr/share/applications/system-rollback.desktop

RUN mkdir -p "$GNUPGHOME" /var/lib/alternatives && chmod 700 "$GNUPGHOME" && \
    bash /tmp/build.sh && \
    python3 /tmp/plasmalogin-fingerprint-apply.py /usr/lib/pam.d/plasmalogin && \
    timeout --kill-after=5s 45s bash /usr/share/james-os/piper-kirigami/verify-image.sh && \
    timeout --kill-after=5s 45s bash /tmp/verimark-libfprint-verify && \
    bash /tmp/kinoite/verify-image.sh && \
    rm -rf /run/dnf /run/setrans /var/cache/dnf /var/cache/libdnf5 \
        /var/cache/ldconfig/aux-cache /var/cache/swcatalog/cache /var/lib/dnf/repos /var/log/dnf5.log* "$GNUPGHOME" && \
    find /tmp -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + && \
    bootc container lint

ARG JAMES_OS_VERSION=45.20261219.1
LABEL containers.bootc="1" \
      org.opencontainers.image.version="${JAMES_OS_VERSION}" \
      org.opencontainers.image.source="https://github.com/jheinem1/james-os"
