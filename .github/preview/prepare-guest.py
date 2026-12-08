"""Provision a password test account only in the disposable VM overlay."""

import json
import os
from pathlib import Path
import sys


def label(path, kind):
    os.setxattr(path, "security.selinux",
                f"system_u:object_r:{kind}:s0\0".encode(), follow_symlinks=False)


def put(path, value, mode=0o644, context="etc_t"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value)
    path.chmod(mode)
    label(path, context)


mount, work = map(Path, sys.argv[1:3])
registry = sys.argv[3]
deployments = list((mount / "ostree/deploy/fedora/deploy").glob("*.0"))
if len(deployments) != 1:
    raise SystemExit("Expected one original Fedora deployment")
etc = deployments[0] / "etc"

password_hash = (work / "guest-password-hash").read_text().strip()
for name, entry in {
    "passwd": "qualify:x:1000:1000:Preview Qualification:/var/home/qualify:/bin/bash",
    "shadow": f"qualify:{password_hash}:20000:0:99999:7:::",
    "group": "qualify:x:1000:",
    "gshadow": "qualify:!::",
}.items():
    path = etc / name
    contents = path.read_text()
    if "qualify:" in contents:
        raise SystemExit("The original Fedora fixture already contains the test account")
    path.write_text(contents + entry + "\n")

home = mount / "ostree/deploy/fedora/var/home/qualify"
ssh = home / ".ssh"
ssh.mkdir(mode=0o700, parents=True)
authorized = ssh / "authorized_keys"
put(authorized, (work / "guest-key.pub").read_text(), 0o600, "ssh_home_t")
for path, context in [(home, "user_home_dir_t"), (ssh, "ssh_home_t"),
                      (authorized, "ssh_home_t")]:
    os.chown(path, 1000, 1000)
    label(path, context)
home.chmod(0o700)

put(etc / "sudoers.d/99-preview-qualification", "qualify ALL=(ALL) NOPASSWD: ALL\n", 0o440)
put(etc / "plasma-setup-done", "")
put(etc / "systemd/system/preview-guest-access.service",
    "[Unit]\nDescription=Enable SSH only in the disposable preview guest\n"
    "After=firewalld.service\n[Service]\nType=oneshot\n"
    "ExecStart=-/usr/bin/firewall-cmd --add-service=ssh\n",
    context="systemd_unit_file_t")
wants = etc / "systemd/system/multi-user.target.wants"
wants.mkdir(parents=True, exist_ok=True)
for name, target in {"sshd.service": "/usr/lib/systemd/system/sshd.service",
                     "preview-guest-access.service": "../preview-guest-access.service"}.items():
    link = wants / name
    if not link.is_symlink():
        link.symlink_to(target)
        label(link, "systemd_unit_file_t")

# This is a dedicated HTTP fixture behind the QEMU host loopback. Its OCI
# payload still has to pass the exact repository signature rule below.
put(etc / "containers/registries.conf.d/99-preview-guest.conf",
    f'[[registry]]\nlocation = "{registry}"\ninsecure = true\n',
    context="container_config_t")
put(etc / "containers/registries.d/99-preview-guest.yaml",
    f'docker:\n  "{registry}":\n    use-sigstore-attachments: true\n',
    context="container_config_t")
put(etc / "containers/preview-qualification.pub", (work / "source/cosign.pub").read_text(),
    context="container_config_t")

# Refuse changes to the physical workstation. This policy exists only on the
# disposable Fedora fixture and follows its own rpm-ostree deployments.
policy = etc / "containers/policy.json"
vendor_policy = deployments[0] / "usr/share/containers/policy.json"
policy_source = policy if policy.exists() else vendor_policy
data = json.loads(policy_source.read_text())
docker = data.setdefault("transports", {}).setdefault("docker", {})
for repository in (f"{registry}/jamesos/signed", f"{registry}/jamesos/unsigned"):
    docker[repository] = [{
        "type": "sigstoreSigned",
        "keyPath": "/etc/containers/preview-qualification.pub",
        "signedIdentity": {"type": "matchRepository"},
    }]
put(policy, json.dumps(data, indent=2) + "\n", context="container_config_t")
