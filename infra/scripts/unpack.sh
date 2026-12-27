#!/bin/bash
# Puts a project's code into ~/work. It runs on the server as the project's account, and gets
# what lib/parcel.py packed on standard input:
#
#   unpack.sh NAME [BRANCH ORIGIN AUTHOR EMAIL]        a folder without Git has only a name
set -euo pipefail

name=$1 branch=${2:-} origin=${3:-} author=${4:-} email=${5:-}

restore_history() {
  git init --quiet
  # origin/HEAD would become an ordinary branch here, and never move again.
  git fetch --quiet --update-head-ok ../history.bundle \
    'refs/heads/*:refs/heads/*' 'refs/tags/*:refs/tags/*' \
    'refs/remotes/origin/*:refs/remotes/origin/*' '^refs/remotes/origin/HEAD'
  git symbolic-ref HEAD "refs/heads/$branch"
  [ -z "$author" ] || git config user.name "$author"
  [ -z "$email" ] || git config user.email "$email"
  [ -n "$origin" ] || return 0
  git remote add origin "$origin"
  if git show-ref --quiet --verify "refs/remotes/origin/$branch"; then
    git branch --quiet --set-upstream-to "origin/$branch"
  fi
}

mkdir -p ~/work
cd ~/work
if [ -e "$name" ]; then
  echo "$PWD/$name is already there. Nothing was changed." >&2
  exit 1
fi

# The folder gets its name last, so a delivery that broke off never looks complete.
incoming=$(mktemp -d ~/work/.incoming.XXXXXX)
trap 'rm -rf "$incoming"' EXIT
tar -xzf - -C "$incoming"
if [ -f "$incoming/history.bundle" ]; then
  if [ -d "$incoming/files" ]; then
    take_files=(git reset --quiet) # keeps the files, so changes that aren't committed stay
  else
    mkdir "$incoming/files"
    take_files=(git reset --quiet --hard)
  fi
  cd "$incoming/files"
  restore_history
  "${take_files[@]}"
  cd ~/work
fi
mv "$incoming/files" "$name"
