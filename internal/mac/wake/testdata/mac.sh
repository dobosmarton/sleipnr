#!/bin/sh
# Stands in for the programs of macOS. The name of the link that a test makes says for which one.
# What it hears and keeps is in the folder of that link.
name=$(basename "$0")
cd "$(dirname "$0")" || exit 1
echo "$name $*" >> heard
case "$name $1" in
  "security -i")
    read -r command
    perl -e 'print pack("H*", $ARGV[0])' "${command##* }" > secret
    ;;
  security*)
    [ ! -f locked ] || exit 36
    [ -f secret ] || exit 44
    if [ "$1" = delete-generic-password ]; then rm secret; else cat secret; fi
    ;;
  "launchctl bootstrap") touch started ;;
  "launchctl bootout") rm started ;;
  "launchctl print") [ -f started ] ;;
  "shortcuts list") [ ! -f added ] || cat added ;;
  "shortcuts sign") cp "$5" "$7" ;;
  open*) cp "$1" opened ;;
esac
