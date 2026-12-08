#!/usr/bin/env bash
set -euo pipefail

scripts=$(dirname "$(realpath "$0")")
mkdir -p "$WORK/vm"
cd "$WORK/vm"

cleanup() {
    if [[ -s guest.pid ]]; then
        guest_pid=$(sudo cat guest.pid)
        if sudo ps -p "$guest_pid" -o args= | grep -Fq 'qemu-system-x86_64'; then
            sudo kill "$guest_pid" 2>/dev/null || true
        fi
        sudo rm -f guest.pid
    fi
    if mountpoint -q root; then
        sudo umount root
    fi
    if [[ -r /sys/block/nbd0/pid ]]; then
        sudo qemu-nbd -d /dev/nbd0
    fi
    rm -f guest-password "$WORK/guest-password-hash" "$WORK/guest-key" "$WORK/guest-key.pub"
    if [[ -e guest.qcow2 ]]; then sudo rm -f guest.qcow2; fi
    rm -f Fedora-Kinoite-QCOW-45-1.4.x86_64.qcow2
}
phase=${1:?Use baseline, qualify, or cleanup}
if [[ "$phase" == cleanup ]]; then
    cleanup
    exit
fi
report_failure() {
    printf 'VM qualification failed at line %s with exit status %s\n' "$1" "$2" >&2
    if [[ -e guest.serial ]]; then
        sudo tail -n 100 guest.serial >&2 || true
    fi
}
trap 'report_failure "$LINENO" "$?"' ERR

ssh_guest() {
    ssh -q -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new \
        -o UserKnownHostsFile="$PWD/known-hosts" -i "$WORK/guest-key" -p 2222 qualify@127.0.0.1 "$@"
}
boot_id() {
    ssh_guest cat /proc/sys/kernel/random/boot_id
}
status() {
    ssh_guest 'rpm-ostree status --json'
}
wait_boot() {
    local previous=${1:-} current
    for _ in {1..100}; do
        if current=$(boot_id) && [[ -n "$current" && "$current" != "$previous" ]]; then
            printf '%s\n' "$current"
            return
        fi
        sleep 4
    done
    return 1
}
reboot_guest() {
    local previous
    previous=$(boot_id)
    ssh_guest sudo systemctl reboot || true
    wait_boot "$previous"
}
expect_deployment() {
    local field=$1 digest=$2
    status | jq -e --arg field "$field" --arg digest "$digest" \
        'any(.deployments[]; .[$field] == true and ."container-image-reference-digest" == $digest)'
}

if [[ "$phase" == baseline ]]; then
    # Reuse the public pending-desktop digest as the Bazzite baseline. The real
    # machine is outside this workflow.
    bazzite="ghcr.io/jheinem1/james-os@$BAZZITE_DIGEST"
    cosign verify --key "$WORK/source/cosign.pub" "$bazzite" |
        jq -e --arg digest "$BAZZITE_DIGEST" 'any(.[]; .critical.image["docker-manifest-digest"] == $digest)'

    base=https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Kinoite/x86_64/images
    image=Fedora-Kinoite-QCOW-45-1.4.x86_64.qcow2
    curl -fLSs --retry 2 "$base/Fedora-Kinoite-45-1.4-x86_64-CHECKSUM" -o CHECKSUM
    curl -fLSs --retry 2 https://fedoraproject.org/fedora.gpg -o fedora.gpg
    gpgv --status-fd 1 --keyring "$PWD/fedora.gpg" CHECKSUM |
        grep -E '^\[GNUPG:\] VALIDSIG 4F50A6114CD5C6976A7F1179655A4B02F577861E '
    echo 'Downloading the pinned Fedora Kinoite disk'
    download=(curl -fLSs --connect-timeout 15 --max-time 420 --speed-limit 1048576 --speed-time 35)
    if ! "${download[@]}" "$base/$image" -o "$image"; then
        mirror=https://mirror.math.princeton.edu/pub/fedora/linux/releases/45/Kinoite/x86_64/images
        "${download[@]}" --continue-at - "$mirror/$image" -o "$image"
    fi
    printf '%s  %s\n' 9ec62e29464258487cb1b9a5f955add03eb8cc69f4500d85f13c0e8ac2b0322a "$image" | sha256sum -c

    qemu-img create -f qcow2 -F qcow2 -b "$image" guest.qcow2 48G
    sudo qemu-nbd -c /dev/nbd0 guest.qcow2
    sudo partprobe /dev/nbd0
    sudo udevadm settle
    sudo growpart /dev/nbd0 3
    fsck_status=0
    sudo e2fsck -pf /dev/nbd0p3 || fsck_status=$?
    ((fsck_status <= 1))
    sudo resize2fs /dev/nbd0p3
    mkdir root
    sudo mount /dev/nbd0p3 root
    umask 077
    openssl rand -hex 8 > guest-password
    openssl passwd -6 -stdin < guest-password > "$WORK/guest-password-hash"
    ssh-keygen -q -t ed25519 -N '' -f "$WORK/guest-key"
    sudo python3 "$scripts/prepare-guest.py" root "$WORK" "$GUEST_FIXTURE"
    sudo umount root
    sudo qemu-nbd -d /dev/nbd0

    cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
    sudo qemu-system-x86_64 -accel kvm -machine q35 -cpu host -smp 3 -m 5120 \
        -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
        -drive if=pflash,format=raw,file=vars.fd \
        -drive if=virtio,format=qcow2,file=guest.qcow2 \
        -device virtio-vga -display none \
        -netdev user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22 -device virtio-net-pci,netdev=net0 \
        -serial file:guest.serial -qmp unix:guest.qmp,server=on,wait=off -daemonize -pidfile guest.pid
    sudo python3 "$scripts/qmp.py" guest.qmp kvm

    fedora_boot=$(wait_boot)
    echo "Fedora fixture boot ID $fedora_boot"
    ssh_guest sudo rpm-ostree rebase "ostree-unverified-registry:$bazzite"
    expect_deployment staged "$BAZZITE_DIGEST"
    bazzite_boot=$(reboot_guest)
    echo "Bazzite boot ID $bazzite_boot"
    expect_deployment booted "$BAZZITE_DIGEST"

    # Reproduce the physical deployment's locally regenerated initramfs.
    ssh_guest sudo rpm-ostree initramfs --enable
    bazzite_boot=$(reboot_guest)
    echo "Bazzite with regenerated initramfs boot ID $bazzite_boot"
    expect_deployment booted "$BAZZITE_DIGEST"
    status | jq -e 'any(.deployments[]; .booted and ."regenerate-initramfs" == true)'
    index=$(status | jq -er '.deployments | to_entries[] | select(.value.booted) | .key')
    ssh_guest sudo ostree admin pin "$index"
    expect_deployment pinned "$BAZZITE_DIGEST"

    # rpm-ostree signed mode requires a fail-closed default even when the
    # destination repository already has its own explicit signature rule.
    ssh_guest sudo bash -se <<'GUEST'
policy=/etc/containers/policy.json
updated=$(mktemp /etc/containers/.preview-policy.XXXXXX)
trap 'rm -f "$updated"' EXIT
jq '.default = [{"type":"reject"}]' "$policy" > "$updated"
chmod --reference="$policy" "$updated"
chcon --reference="$policy" "$updated"
mv -- "$updated" "$policy"
GUEST
    exit
fi

test "$phase" = qualify
expect_deployment booted "$BAZZITE_DIGEST"
expect_deployment pinned "$BAZZITE_DIGEST"

# The unsigned repository holds the same bytes and is subject to the same
# guest policy. Refusal must occur before any deployment is staged.
if ssh_guest sudo rpm-ostree rebase \
    "ostree-image-signed:registry:$GUEST_FIXTURE/jamesos/unsigned@$CANDIDATE_DIGEST" \
    > unsigned.log 2>&1; then
    echo "Unsigned candidate was accepted" >&2
    exit 1
fi
cat unsigned.log
grep -Eqi 'no signatures? (exists?|found)|signature was required|missing (a )?signature' unsigned.log
status | jq -e 'all(.deployments[]; .staged != true)'

ssh_guest sudo rpm-ostree rebase \
    "ostree-image-signed:registry:$GUEST_FIXTURE/jamesos/signed@$CANDIDATE_DIGEST"
expect_deployment staged "$CANDIDATE_DIGEST"
expect_deployment booted "$BAZZITE_DIGEST"
expect_deployment pinned "$BAZZITE_DIGEST"
ssh_guest systemctl is-active ostree-finalize-staged.service

kinoite_boot=$(reboot_guest)
echo "Kinoite boot ID $kinoite_boot"
expect_deployment booted "$CANDIDATE_DIGEST"
expect_deployment pinned "$BAZZITE_DIGEST"
status | jq -e --arg version "$IMAGE_VERSION" 'any(.deployments[]; .booted and .version == $version and ."regenerate-initramfs" == true)'
ssh_guest 'set -eu; state=$(getenforce); test "$state" = Enforcing; echo "$state"; systemctl is-active plasmalogin.service; test -c /dev/ntsync; ls -l /dev/ntsync; uname -r; df -BM /boot /boot/efi'
boot_bytes=$(ssh_guest 'k="$(uname -r)"; for d in /boot/ostree/*; do if test -f "$d/vmlinuz-$k" && test -s "$d/initramfs-$k.img"; then stat -c %s "$d/vmlinuz-$k" "$d/initramfs-$k.img"; fi; done' |
    awk '{n+=$1} END {print n+0}')
# The physical preflight had 361 MiB free before adding a deployment.
((boot_bytes > 0 && boot_bytes < 361 * 1024 ** 2))
echo "Kinoite kernel and regenerated initramfs: $boot_bytes bytes"

# This enters a normal password at Plasma Login Manager. The SSH key is
# used only for observation and cannot satisfy the Wayland session check.
sleep 10
sudo python3 "$scripts/qmp.py" guest.qmp login < guest-password
wayland=''
for _ in {1..45}; do
    wayland=$(ssh_guest 'for id in $(loginctl list-sessions --no-legend | awk "\$3 == \"qualify\" {print \$1}"); do s=$(loginctl show-session "$id" -p Type -p Remote -p Active -p Service); if grep -qx Type=wayland <<<"$s" && grep -qx Remote=no <<<"$s" && grep -qx Active=yes <<<"$s"; then printf "%s\n" "$s"; break; fi; done')
    if [[ -n "$wayland" ]]; then break; fi
    sleep 2
done
printf '%s\n' "$wayland"
grep -Eiq '^Service=(plasma|sddm)' <<< "$wayland"

ssh_guest sudo rpm-ostree rollback
expect_deployment booted "$CANDIDATE_DIGEST"
status | jq -e --arg digest "$BAZZITE_DIGEST" '.deployments[0]."container-image-reference-digest" == $digest'
rollback_boot=$(reboot_guest)
echo "Rollback boot ID $rollback_boot"
expect_deployment booted "$BAZZITE_DIGEST"
expect_deployment pinned "$BAZZITE_DIGEST"
ssh_guest 'set -eu; systemctl is-active plasmalogin.service; state=$(getenforce); test "$state" = Enforcing; echo "$state"; uname -r'
jq -n --arg candidate "$CANDIDATE_DIGEST" --arg bazzite "$BAZZITE_DIGEST" \
    --arg boot "$kinoite_boot" --arg rollback "$rollback_boot" --argjson bootBytes "$boot_bytes" \
    '{candidate:$candidate, bazziteBaseline:$bazzite, kinoiteBootId:$boot, rollbackBootId:$rollback,
      kernelAndInitramfsBytes:$bootBytes, kvm:true, unsignedRejected:true, signedAdmission:true,
      passwordWaylandLogin:true, rollback:true, baselinePinned:true, selinuxEnforcing:true}' > "$WORK/qualification.json"
cat "$WORK/qualification.json"
