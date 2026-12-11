#!/usr/bin/env bash
# Prepare an Ubuntu 24.04 lab VM for the ANL4 orchestrator. Run as root.
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Run as root: sudo ./bootstrap.sh" >&2
  exit 1
fi

id -u lab >/dev/null 2>&1 || useradd -m -s /bin/bash lab

apt-get update
apt-get install -y docker.io chrony openssh-server curl
systemctl enable --now docker chrony ssh

# SCTP for N2 and TUN for UERANSIM.
modprobe sctp || true
echo sctp > /etc/modules-load.d/anl4.conf
mkdir -p /dev/net
if [[ ! -c /dev/net/tun ]]; then
  mknod /dev/net/tun c 10 200
fi
chmod 666 /dev/net/tun

sysctl -w net.ipv4.ip_forward=1
echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-anl4.conf

usermod -aG docker lab

if [[ -n "${SSH_PUBLIC_KEY:-}" ]]; then
  install -d -m 700 -o lab -g lab /home/lab/.ssh
  printf '%s\n' "${SSH_PUBLIC_KEY}" > /home/lab/.ssh/authorized_keys
  chown lab:lab /home/lab/.ssh/authorized_keys
  chmod 600 /home/lab/.ssh/authorized_keys
fi

echo "Bootstrap complete. Log out and back in (or 'newgrp docker') so lab can use Docker."
echo "Check: docker version && ip -br link"