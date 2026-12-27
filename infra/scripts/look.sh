#!/bin/bash
# Tells the wizard what is already set up. It only looks, as root, and prints one fact per line.
#
#   look.sh 100.64.0.2 p1 p2 p1/app    the phone's address, the projects, and folders in ~/work
set -euo pipefail

phone=$1
shift
[ ! -f /etc/sleipnr/setup ] || echo "setup $(cat /etc/sleipnr/setup)"
for project in "$@"; do
  if [[ $project == */* ]]; then
    [ ! -d "/home/${project%%/*}/work/${project#*/}" ] || echo "code $project"
    continue
  fi
  account=$(id -u "$project" 2> /dev/null) || continue
  [ ! -s "/home/$project/.config/sleipnr/claude.env" ] || echo "claude $project"
  # Rex writes down which device a request came from.
  ! journalctl "_UID=$account" -q --no-pager | grep -F " remote=$phone:" > /dev/null || echo "phone $project"
done
