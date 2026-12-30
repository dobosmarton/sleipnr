#!/bin/bash
# Tells the wizard what is already set up. It only looks, as root, and prints one fact per line.
#
#   look.sh 100.64.0.2 p1 p2 p1/app    the phone's address, the projects, and folders in ~/work
set -euo pipefail

phone=$1
shift
[ ! -f /etc/sleipnr/setup ] || echo "setup $(cat /etc/sleipnr/setup)"
# What Tailscale runs with now. A new setting counts only from its next start on.
running=$(tr '\0' '\n' < "/proc/$(systemctl show -p MainPID --value tailscaled.service)/environ")
if grep -qx TS_SSH_DISABLE_SFTP=true <<< "$running" && grep -qx TS_SSH_DISABLE_FORWARDING=true <<< "$running"; then
  echo "tailscale limited"
fi
# Who commits there, as a fingerprint. The project could have replaced the file with anything.
author_of() {
  local setting
  for setting in user.name user.email; do
    timeout 5 git config --file "$1" --default '' --get "$setting" 2> /dev/null || return 1
  done | sha256sum | cut -d' ' -f1
}
for project in "$@"; do
  if [[ $project == */* ]]; then
    folder=/home/${project%%/*}/work/${project#*/}
    [ ! -d "$folder" ] || echo "code $project"
    [ ! -f "$folder/.git/config" ] || echo "author $project $(author_of "$folder/.git/config" || true)"
    continue
  fi
  account=$(id -u "$project" 2> /dev/null) || continue
  [ ! -s "/home/$project/.config/sleipnr/claude.env" ] || echo "claude $project"
  shared=/etc/sleipnr/files/$project.json
  [ ! -f "$shared" ] || echo "shared $project $(sha256sum < "$shared" | cut -d' ' -f1)"
  # Rex writes down which device a request came from.
  ! journalctl "_UID=$account" -q --no-pager | grep -F " remote=$phone:" > /dev/null || echo "phone $project"
done
