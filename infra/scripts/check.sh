#!/bin/bash
# Tests that a server is complete and closed. infra/server.py runs it on the server as root.
# It changes nothing. A test that cannot run counts as failed.
#
#   check.sh MAC_ADDRESS p1 p2
set -uo pipefail

failed=0
check() {
  local what=$1
  shift
  if "$@" > /dev/null 2>&1; then
    echo "ok    $what"
  else
    echo "FAIL  $what"
    failed=1
  fi
}

# sudo opens a real login session, which is what makes a project's files private.
as() { sudo -H -u "$1" -- "${@:2}"; }
# For commands that talk to the project's own Rex or service manager.
in_session() { as "$1" env XDG_RUNTIME_DIR="/run/user/$(id -u "$1")" "${@:2}"; }
service_is() { in_session "$1" systemctl --user "is-$2" rex.service; }
rex_process() { in_session "$1" systemctl --user show -p MainPID --value rex.service; }
only_owner_may_connect() {
  local pid options
  pid=$(rex_process "$1")
  options=$(tr '\0' ' ' < "/proc/$pid/cmdline") &&
    [[ $options == *" --tailscale "* && $options != *allow* && $options != *tag* ]]
}
# Runs a command where the project's programs run. They have a view and a network of their own.
inside() {
  local pid
  pid=$(rex_process "$1") && [ "$pid" -gt 0 ] &&
    nsenter --mount --net --target "$pid" runuser -u "$1" -- "${@:2}"
}
sees_only_itself() { inside "$1" test -e /proc/self && ! inside "$1" test -e /proc/1; }
# The admin may ask, which proves that the question is right.
systemd_tells_nothing() {
  local systemd=org.freedesktop.systemd1 ask
  ask=(busctl call "$systemd" /org/freedesktop/systemd1)
  local all=("${ask[@]}" "$systemd.Manager" GetUnitProcesses s cron.service)
  local one=("${ask[@]}/unit/cron_2eservice" "$systemd.Service" GetProcesses)
  "${all[@]}" && refused "$1" "${all[@]}" && "${one[@]}" && refused "$1" "${one[@]}"
}
# The first command proves that the account works, so a missing account doesn't look like a refusal.
refused() { as "$1" true && ! as "$@"; }
no_cron() { grep -q 'not allowed to use this program' <<< "$(as "$1" crontab -l 2>&1)"; }
inactive() { [ "$(systemctl is-active "$1")" = inactive ]; }
masked() { [ "$(systemctl is-enabled "$1")" = masked ]; }
amazon_agent_off() {
  [ -z "$(pgrep -u root -f '^/snap/amazon-ssm-agent/')" ] &&
    ! systemctl is-enabled snap.amazon-ssm-agent.amazon-ssm-agent.service
}
not_at_boot() { ! systemctl is-enabled "$1"; }
installed() { [ "$(dpkg-query -W -f '${db:Status-Status}' "$1")" = installed ]; }
on_disk() { [ "$(stat -f -c %T "$1")" != tmpfs ]; }
mode_is() { [ "$(stat -c '%a %U' "$2")" = "$1" ]; }
connectors_off() {
  as "$1" python3 -c 'import json, pathlib, sys
path = pathlib.Path.home() / ".claude/settings.json"
sys.exit(json.loads(path.read_text())["disableClaudeAiConnectors"] is not True)'
}

connected_apps() {
  in_session "$1" rex client ls --json | python3 -c 'import json, sys
for client in json.load(sys.stdin)["clients"]:
    if client["info"]["kind"] == "app":
        label = " ".join(client["info"].get("label", "An app").split())
        print(client["client_id"], client["connection_state"], label)'
}
# An agent could otherwise use the Rex app on your Mac or phone, for example to open a web address
# or to paste your clipboard. If an app does accept this action, it scrolls by no lines at all.
check_apps() {
  local project=$1 apps id state label answer
  apps=$(connected_apps "$project") || { check "$project's connected apps can be listed" false; return; }
  while read -r id state label; do
    [ -n "$id" ] || continue
    if [ "$state" != connected ]; then
      echo "info  $label is not connected, so its Remote Control setting was not tested"
      continue
    fi
    answer=$(in_session "$project" timeout 15 rex -C "$id" "do" client.scroll.lines count=0 2>&1)
    check "$project can't control Rex on $label" grep -q "not accepting actions" <<< "$answer"
  done <<< "$apps"
}

first_setup_done() { [ "$(cloud-init status)" = 'status: done' ]; }
idle_check_works() {
  systemctl is-active sleipnr-idle.timer && systemctl is-enabled sleipnr-idle.timer &&
    [ "$(systemctl show -p Result --value sleipnr-idle.service)" = success ]
}
updates_itself() {
  local settings
  settings=$(apt-config dump --format '%f=%v%n') && installed unattended-upgrades &&
    grep -qx 'APT::Periodic::Update-Package-Lists=1' <<< "$settings" &&
    grep -qx 'APT::Periodic::Unattended-Upgrade=1' <<< "$settings" &&
    grep -qx 'Unattended-Upgrade::Origins-Pattern::=site=pkgs.tailscale.com' <<< "$settings"
}
updates_soon_after_a_start() {
  local unit=apt-daily-upgrade
  systemctl is-active "$unit.timer" && systemctl is-enabled "$unit.timer" &&
    [ "$(systemctl show -p RandomizedDelayUSec --value "$unit.timer")" = 5min ] &&
    grep -qw apt-daily.service <<< "$(systemctl show -p Wants --value "$unit.service")"
}
# After days of sleep, the updates need a few minutes. A new server gets its first ones a day later.
just_started() { [ "$(cut -d. -f1 /proc/uptime)" -lt $((15 * 60)) ]; }
in_last_3_days() { [ -n "$(find "$1" -mtime -3)" ]; }
looked_for_updates() { just_started || in_last_3_days /var/lib/apt/periodic/update-success-stamp; }
installed_updates() {
  just_started || in_last_3_days /var/lib/apt/periodic/upgrade-stamp || in_last_3_days /etc/machine-id
}
only_tailscale_listens() {
  local listeners
  listeners=$(ss -Htlnp) && ! grep -vE '(127\.[0-9.]+|\[::1\])(%[a-z0-9]+)?:[0-9]+ |"tailscaled"' <<< "$listeners"
}
no_aws_credentials() {
  local base=http://169.254.169.254/latest token code
  token=$(curl -sf -m 3 -X PUT "$base/api/token" -H 'X-aws-ec2-metadata-token-ttl-seconds: 30') || return 1
  code=$(curl -s -m 3 -o /dev/null -w '%{http_code}' -H "X-aws-ec2-metadata-token: $token" \
    "$base/meta-data/iam/security-credentials/")
  [ "$code" = 404 ]
}
INTERNET=(timeout 5 bash -c '< /dev/tcp/pkgs.tailscale.com/443')
# Both pass by an account's login program, so they would open what a file account keeps closed.
no_ssh_extras() {
  local running
  running=$(tr '\0' '\n' < "/proc/$(systemctl show -p MainPID --value tailscaled.service)/environ") &&
    grep -qx TS_SSH_DISABLE_SFTP=true <<< "$running" &&
    grep -qx TS_SSH_DISABLE_FORWARDING=true <<< "$running"
}
# The way Tailscale starts a command. The exchange must answer, or a broken account would look safe.
only_exchanges_files() {
  local answer
  answer=$(su -l "$1-files" -c 'echo a shell is open') &&
    [ "$answer" = '{"sleipnr": "shared files"}' ]
}
has_no_other_rights() {
  local account=$1 project=$2
  [ "$(id -Gn "$account")" = "$account" ] && refused "$account" sudo -n true &&
    refused "$account" ls "/home/$project" && [ "$(passwd -S "$account" | cut -d' ' -f2)" = L ]
}
# It has to answer, or a broken gatekeeper would look safe.
gatekeeper_refuses_others() {
  local answer
  answer=$(inside "$1" git ls-remote sleipnr::sleipnr/example:.git 2>&1)
  grep -q "This project doesn't use sleipnr/example" <<< "$answer"
}
# What keeps a gatekeeper away from this server and the tailnet. A Linux that can't do it says nothing.
can_close_the_network() {
  local try=(systemd-run --quiet --collect --wait --pipe)
  "${try[@]}" "${INTERNET[@]}" && ! "${try[@]}" --property=IPAddressDeny=any "${INTERNET[@]}"
}
hides_from_project() { [ -d "$2" ] && refused "$1" ls "$2"; }
only_project_may_ask() { as "$1" test -w "$2" && refused "$3" test -w "$2"; }
repositories_of() {
  python3 -c 'import json, sys
print(*json.load(open(sys.argv[1])), sep="\n")' "/etc/sleipnr/github/$1/repositories.json" 2> /dev/null
}
# With the address that everyone uses, and without asking anybody for a password.
reaches_repository() { inside "$1" env GIT_TERMINAL_PROMPT=0 git ls-remote "https://github.com/$2.git" HEAD; }
list_is_the_admins() {
  local list=/etc/sleipnr/files/$1.json
  [ ! -e "$list" ] || { mode_is "640 root" "$list" && refused "$1" test -w "$list"; }
}
cannot_reach() { "${INTERNET[@]}" && ! timeout 4 bash -c "< /dev/tcp/$1/$2"; }
knows_nothing_from_aws() {
  inside "$1" "${INTERNET[@]}" && ! inside "$1" curl -s -m 3 http://169.254.169.254/
}

# Opens a small site on every address of one place, and looks for it from everywhere. It must open
# at home, which proves that the site is there, and nowhere else. It ends with its standard input.
SITE='import socket, sys
site = socket.create_server(("", 0), family=socket.AF_INET6, dualstack_ipv6=True)
print(site.getsockname()[1], flush=True)
sys.stdin.read()'
at() { if [ "$1" = server ]; then "${@:2}"; else inside "$@"; fi; }
opens_only_at_home() {
  local home=$1 port from to result
  coproc site { at "$home" timeout 60 python3 -c "$SITE"; }
  from=${site[0]} to=${site[1]}
  read -r port <&"$from" && is_only_at_home "$port" "$@"
  result=$?
  exec {to}>&-
  wait
  return "$result"
}
is_only_at_home() {
  local port=$1 home=$2 address addresses place
  read -ra addresses <<< "localhost $(at "$home" hostname -I)"
  for address in "${addresses[@]}"; do
    at "$home" timeout 3 bash -c "< /dev/tcp/$address/$port" || return 1
    for place in "${@:3}"; do
      [ "$place" = "$home" ] || ! at "$place" timeout 3 bash -c "< /dev/tcp/$address/$port" || return 1
    done
  done
}

# An update is news, not a failure. Ubuntu refreshes its list of versions about once a day.
show_version() {
  local current newest
  current=$(dpkg-query -W -f '${Version}' "$1" 2> /dev/null) || return 0
  newest=$(apt-cache policy "$1" | awk '$1 == "Candidate:" { print $2 }')
  if [ "$current" = "$newest" ]; then
    echo "info  $1 $current is the newest version"
  else
    echo "info  $1 $current is installed and $newest is available: run setup to upgrade"
  fi
}

# Also news: the updates of today are done, and these came later.
show_waiting_updates() {
  local waiting
  waiting=$(apt list --upgradable 2> /dev/null | grep -E '^(tailscale/|[^ ]+-security)' | cut -d/ -f1 | xargs)
  [ -z "$waiting" ] || echo "info  the server installs these updates by itself within a day of use: $waiting"
}

main() {
  local mac=$1 package project other repository
  shift

  check "the first setup finished" first_setup_done
  check "temporary files are on the disk" on_disk /tmp
  check "the idle check runs" idle_check_works
  check "the server pauses after 60 idle minutes" grep -qx IDLE_MINUTES=60 /etc/sleipnr/idle.conf
  check "a start that nobody uses ends after 15 minutes" grep -qx UNUSED_MINUTES=15 /etc/sleipnr/idle.conf
  check "nothing keeps the server on" test ! -e /etc/sleipnr/keep-on
  check "the server updates itself, Tailscale included" updates_itself
  check "the updates come soon after a start" updates_soon_after_a_start
  check "it looked for updates in the last 3 days, unless it just started" looked_for_updates
  check "its updates worked in the last 3 days, unless it just started or is new" installed_updates
  show_waiting_updates
  for unit in ssh.socket ssh.service; do
    check "ordinary SSH is off ($unit)" inactive "$unit"
    check "nothing can start it again ($unit)" masked "$unit"
  done
  check "Amazon's agent can't open terminals here" amazon_agent_off
  check "only Tailscale accepts connections" only_tailscale_listens
  check "SSH opens no tunnels and copies no files" no_ssh_extras
  check "the server has no AWS credentials" no_aws_credentials
  check "the server can't reach the Mac" cannot_reach "$mac" 22
  check "no project reaches the server's own ports" opens_only_at_home server "$@"
  check "the gatekeepers' network can be closed" can_close_the_network

  for package in rex claude-code; do
    check "$package is installed" installed "$package"
    show_version "$package"
  done
  # These serve several people from one place. Each project runs its own Rex instead.
  for unit in rex.service rex.socket rex-login-server.service rex-login-server.socket; do
    check "Rex's shared mode is off ($unit)" not_at_boot "$unit"
  done

  for project in "$@"; do
    check "$project has a private home" mode_is "700 $project" "/home/$project"
    check "$project keeps running after logout" test -e "/var/lib/systemd/linger/$project"
    check "$project makes private files" [ "$(as "$project" bash -lc umask)" = 0077 ]
    check "$project has no admin rights" refused "$project" sudo -n true
    check "$project can't open the admin's files" refused "$project" ls /home/ubuntu
    check "$project sees only its own programs" sees_only_itself "$project"
    check "systemd tells $project nothing about programs" systemd_tells_nothing "$project"
    check "$project's sites open only in $project" opens_only_at_home "$project" server "$@"
    check "$project reaches the internet" inside "$project" "${INTERNET[@]}"
    check "$project knows the server's own name" inside "$project" getent hosts "$(hostname)"
    check "$project can't ask AWS about the server" knows_nothing_from_aws "$project"
    check "$project can't use the server's Tailscale" refused "$project" tailscale status
    check "$project can't use cron, which runs outside its network" no_cron "$project"
    check "$project's file account only exchanges shared files" only_exchanges_files "$project"
    check "$project's file account has no other rights" has_no_other_rights "$project-files" "$project"
    check "$project's gatekeeper refuses other repositories" gatekeeper_refuses_others "$project"
    check "$project's gatekeeper has no other rights" has_no_other_rights "$project-github" "$project"
    check "$project can't read its GitHub keys" hides_from_project "$project" "/etc/sleipnr/github/$project"
    check "$project can't change what was checked" hides_from_project "$project" "/var/lib/sleipnr/github/$project"
    for repository in $(repositories_of "$project"); do
      check "$project reaches $repository" reaches_repository "$project" "$repository"
    done
    check "$project can't change what is shared" list_is_the_admins "$project"
    check "$project loads no claude.ai connectors" connectors_off "$project"
    check "$project's Claude reports to Rex" grep -q 'rex .*--agent claude' "/home/$project/.claude/settings.json"
    check "$project's Rex runs" service_is "$project" active
    check "$project's Rex starts at boot" service_is "$project" enabled
    check "$project's Rex admits only its owner" only_owner_may_connect "$project"
    check_apps "$project"
    for other in "$@"; do
      [ "$other" != "$project" ] || continue
      check "$project can't open $other's files" refused "$project" ls "/home/$other"
      check "$project can't exchange $other's files" refused "$project" ls "/run/sleipnr-files/$other"
      check "$project can't ask $other's gatekeeper" only_project_may_ask "$other" "/run/sleipnr-github/$other/gate" "$project"
    done
  done
  return "$failed"
}

# The script arrives on standard input. This keeps the commands in it from reading that.
main "$@" < /dev/null
