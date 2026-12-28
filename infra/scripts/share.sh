#!/bin/bash
# Says which files a project shares with the Mac. It runs on the server as root, so only a
# connection that you confirmed can change this. The project can read its own list.
#
#   share.sh p1 '{"app": {"to_server": [".env"], "both_ways": ["research"]}}'
#   share.sh p1 '{"data": {"to_server": [], "both_ways": ["."]}}'    a whole folder
set -euo pipefail

project=$1 shared=$2
list=/etc/sleipnr/files/$project.json
draft=$(mktemp "$list.XXXXXX")
trap 'rm -f "$draft"' EXIT
printf '%s' "$shared" > "$draft"
chown "root:$project" "$draft"
chmod 0640 "$draft"
mv "$draft" "$list"
