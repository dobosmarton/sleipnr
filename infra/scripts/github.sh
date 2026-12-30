#!/bin/bash
# Says which repositories on GitHub a project may use, and gives its gatekeeper a key for one.
# It runs on the server as root, so only a connection that you confirmed can change this. Keys
# that it has already stay. What isn't named here is gone afterwards, also its key.
#
#   github.sh p1 me/app app me/data data        each repository, and its folder in ~/work
#
# The new key is set in front of this script, because everyone can read the arguments of a program:
#   NEW_KEY_FOR=me/app NEW_KEY=...
set -euo pipefail
umask 077

project=$1
shift
folder=/etc/sleipnr/github/$project

keep_keys() {
  local draft=$1 file
  shift
  mkdir "$draft/keys"
  while [ $# -gt 0 ]; do
    file=${1/\//@}
    if [ "$1" = "${NEW_KEY_FOR:-}" ]; then
      printf '%s\n' "$NEW_KEY" > "$draft/keys/$file"
    elif [ -f "$folder/keys/$file" ]; then
      cp "$folder/keys/$file" "$draft/keys/$file"
    fi
    shift 2
  done
}

save_for_gatekeeper() {
  local draft
  draft=$(mktemp -d "$folder/.draft.XXXXXX")
  # shellcheck disable=SC2064  # the name is needed now
  trap "rm -rf '$draft'" EXIT
  keep_keys "$draft" "$@"
  python3 -c 'import json, sys
print(json.dumps(dict(zip(sys.argv[1::2], sys.argv[2::2], strict=True))))' "$@" > "$draft/repositories.json"
  chgrp -R "$project-github" "$draft"
  chmod -R u=rwX,g=rX,o= "$draft"
  rm -rf "$folder/keys"
  mv "$draft/keys" "$draft/repositories.json" "$folder"
}

rules_for_git() {
  PYTHONPATH=/usr/local/lib/sleipnr python3 -sP -m gatekeeper.addresses "$folder/repositories.json"
}

# Runs as the project's account, and gets Git's rules on standard input.
tell_project() {
  umask 077
  cd "$HOME"
  cat > .config/sleipnr/git
  if [ -s .config/sleipnr/git ]; then
    claude mcp get sleipnr > /dev/null 2>&1 ||
      claude mcp add --scope user sleipnr -- /usr/local/bin/sleipnr-tools
  else
    claude mcp remove --scope user sleipnr > /dev/null 2>&1 || true
  fi
}

save_for_gatekeeper "$@"
rules_for_git | runuser -u "$project" -- env HOME="/home/$project" \
  bash -euo pipefail -c "$(declare -f tell_project); tell_project"
