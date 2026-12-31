#!/bin/bash
# Tells the wizard which repositories on GitHub each project may use, and asks GitHub whether the
# keys for them still work. It only looks, as root, and never prints a key. One line for each.
#
#   look_at_keys.sh p1 p2
set -euo pipefail

for project in "$@"; do
  settings=/etc/sleipnr/github/$project/settings.json
  [ -f "$settings" ] || continue
  runuser -u "$project-github" -- \
    /usr/local/lib/sleipnr/sleipnr-server saved-keys "$project" "$settings"
done
