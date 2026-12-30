#!/bin/bash
# Installs the software and the project accounts. infra/server.py runs it on the server as root.
# It can run again at any time: it upgrades the software and only changes what differs.
#
#   setup.sh dev1 p1 p2
set -euo pipefail
umask 022
export DEBIAN_FRONTEND=noninteractive

# Trusts a package source only if its key is the one named here.
add_source() {
  local name=$1 fingerprint=$2 key_url=$3 source=$4 found
  curl -fsSL --retry 3 "$key_url" -o "$work/$name.key"
  found=$(gpg --batch --show-keys --with-colons "$work/$name.key" |
    awk -F: '$1 == "pub" { main = 1 } $1 == "fpr" && main { print $10; main = 0 }')
  if [ "$found" != "$fingerprint" ]; then
    echo "The signing key of $name changed. Expected $fingerprint, got: $found" >&2
    exit 1
  fi
  gpg --batch --yes --dearmor --output "/usr/share/keyrings/$name.gpg" < "$work/$name.key"
  chmod 0644 "/usr/share/keyrings/$name.gpg"
  echo "deb [arch=arm64 signed-by=/usr/share/keyrings/$name.gpg] $source" \
    > "/etc/apt/sources.list.d/$name.list"
}

install_software() {
  add_source rex E28636AC71905C6DDE40C1EDFAA6B80F641307A7 \
    https://pkgs.superlogical.com/rex/keys/rex.asc \
    "https://pkgs.superlogical.com/rex/apt stable main"
  # The "stable" channel is about a week behind, so it can lack the newest models.
  add_source claude-code 31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE \
    https://downloads.claude.ai/keys/claude-code.asc \
    "https://downloads.claude.ai/claude-code/apt/latest latest main"

  # Ubuntu has an unrelated package that is also called rex. This keeps it out.
  cat > /etc/apt/preferences.d/rex << 'PIN'
Package: rex
Pin: origin pkgs.superlogical.com
Pin-Priority: 1001

Package: rex
Pin: release *
Pin-Priority: -1
PIN

  # Always the newest release. A maker who withdraws one offers an older version instead.
  apt-get update -q
  apt-get install -q -y --allow-downgrades rex claude-code
  dpkg-query -W -f 'Installed: ${Package} ${Version}\n' rex claude-code
}

# Tailscale SSH replaces ordinary SSH. The first boot turned that off, but cloud-init asks for it
# again at every boot, and only a masked service doesn't start then.
turn_off_ssh() {
  systemctl mask -q --now ssh.socket ssh.service
}

# Amazon's images bring an agent that opens a root terminal for anyone with the full AWS sign-in,
# without Tailscale. A disabled snap has no service left that could start.
turn_off_amazon_agent() {
  if systemctl is-enabled -q snap.amazon-ssm-agent.amazon-ssm-agent.service 2> /dev/null; then
    snap disable amazon-ssm-agent
  fi
}

# The texts of the other files are in variables: see setup_script in lib/servers.py.
install_idle_check() {
  mkdir -p /etc/sleipnr
  cat > /etc/sleipnr/idle.conf << 'CONF'
IDLE_MINUTES=60
# After a start that nobody used, for example to read an old conversation.
UNUSED_MINUTES=15
# Average use of one processor core, in percent, that counts as work.
CPU_PERCENT=10
CONF
  printf '%s' "$IDLE_CHECK" > "$work/idle"
  install -m 0755 "$work/idle" /usr/local/sbin/sleipnr-idle
  cat > /etc/systemd/system/sleipnr-idle.service << 'UNIT'
[Unit]
Description=Power off when no project is working
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/sleipnr-idle
UNIT
  cat > /etc/systemd/system/sleipnr-idle.timer << 'UNIT'
[Unit]
Description=Check every five minutes whether any project is working
[Timer]
OnBootSec=5min
OnUnitActiveSec=5min
AccuracySec=1s
[Install]
WantedBy=timers.target
UNIT
  # The server counts as in use from now on. Otherwise a new one, which started long ago but was
  # never used, would power off at once. This also replaces notes from an older version.
  local uptime
  uptime=$(cut -d. -f1 /proc/uptime)
  echo "$uptime 0 $uptime yes" > /run/sleipnr-idle
  systemctl daemon-reload
  systemctl enable -q --now sleipnr-idle.timer
}

install_claude_login() {
  printf '%s' "$CLAUDE_LOGIN" > "$work/claude-login"
  install -m 0755 "$work/claude-login" /usr/local/bin/sleipnr-claude-login
}

# An account sees only its own running programs. The arguments of a program can hold a password.
hide_programs() {
  mkdir -p /etc/systemd/system/user@.service.d
  cat > /etc/systemd/system/user@.service.d/sleipnr.conf << 'CONF'
[Service]
ProtectProc=invisible
CONF
  # Without this, systemd itself would still tell everyone, for example in "systemctl status". A
  # rule that names no interface is an error, and then D-Bus ignores the whole file.
  local systemd=org.freedesktop.systemd1 kind
  {
    echo '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"'
    echo '  "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">'
    echo '<busconfig><policy context="default">'
    echo "  <deny send_destination=\"$systemd\" send_interface=\"$systemd.Manager\" send_member=\"GetUnitProcesses\"/>"
    for kind in Service Slice Scope Socket Mount Swap; do
      echo "  <deny send_destination=\"$systemd\" send_interface=\"$systemd.$kind\" send_member=\"GetProcesses\"/>"
    done
    echo '</policy></busconfig>'
  } > /etc/dbus-1/system.d/sleipnr.conf
  systemctl reload dbus.service
}

install_networks() {
  printf '%s' "$NETWORK" > "$work/network"
  install -m 0755 "$work/network" /usr/local/sbin/sleipnr-network
  cat > /etc/systemd/system/sleipnr-network@.service << 'UNIT'
[Unit]
Description=Private network of %i
Wants=network-online.target
After=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/sleipnr-network %i
ExecReload=/usr/local/sbin/sleipnr-network %i
UNIT
  # The server looks up names on its own localhost, which a project can't reach. This address of AWS
  # is the same on every server. It doesn't know the names of devices on the tailnet.
  # /etc/resolv.conf leads to this file name, in a folder that each project sees this one instead of.
  mkdir -p /etc/sleipnr/resolve
  echo 'nameserver 169.254.169.253' > /etc/sleipnr/resolve/stub-resolv.conf
  # That address doesn't know the server's own name either, and some programs look it up.
  grep -q "[[:space:]]$(hostname)\$" /etc/hosts || echo "127.0.1.1 $(hostname)" >> /etc/hosts
  # Two ways around a private network. cron runs programs outside of it: projects use systemd timers
  # instead. And the server's own Tailscale makes connections for every account that can ask it.
  printf 'root\nubuntu\n' > /etc/cron.allow
  mkdir -p /etc/systemd/system/tailscaled.service.d
  cat > /etc/systemd/system/tailscaled.service.d/sleipnr.conf << 'CONF'
[Service]
RuntimeDirectoryMode=0700
# Copying files and opening tunnels pass by an account's login program, so nobody may do either.
Environment=TS_SSH_DISABLE_SFTP=true TS_SSH_DISABLE_FORWARDING=true
CONF
  # All of this counts from Tailscale's next start on. A restart now would cut off this setup, so
  # the wizard does that afterwards. This one can't wait.
  chmod 0700 /run/tailscale
}

# What lets the Mac exchange the files that a project shares, and nothing else. See file_door.py.
install_file_exchange() {
  local folder=/usr/local/lib/sleipnr
  mkdir -p "$folder/lib" "$folder/empty" /etc/sleipnr/files
  printf '%s' "$EXCHANGE" > "$folder/exchange.py"
  printf '%s' "$SHARED_FOLDER" > "$folder/lib/shared_folder.py"
  printf '%s' "$JSON_SHAPES" > "$folder/lib/json_shapes.py"
  printf '%s' "$SHARED_LIST" > "$folder/lib/shared_list.py"
  printf '%s' "$FRAMES" > "$folder/lib/frames.py"
  printf '%s' "$FILE_DOOR" > "$work/file-door"
  install -m 0755 "$work/file-door" /usr/local/bin/sleipnr-file-door
  cat > /etc/systemd/user/sleipnr-files.socket << 'UNIT'
[Unit]
Description=Where the Mac asks for shared files
[Socket]
ListenStream=/run/sleipnr-files/%u/exchange
SocketMode=0666
Accept=yes
[Install]
WantedBy=sockets.target
UNIT
  cat > /etc/systemd/user/sleipnr-files@.service << UNIT
[Unit]
Description=Exchanges shared files with the Mac
CollectMode=inactive-or-failed
[Service]
ExecStart=/usr/bin/python3 -Es $folder/exchange.py
StandardInput=socket
StandardOutput=socket
StandardError=journal
UMask=0077
UNIT
}

# Tailscale lets the Mac use this account without asking you to confirm it. So it has no shell, no
# password and no group of the project. All it can reach is the socket in this folder.
add_file_account() {
  local project=$1 account=$1-files
  id "$account" > /dev/null 2>&1 || useradd --system --user-group --no-create-home \
    --home-dir /usr/local/lib/sleipnr/empty --shell /usr/local/bin/sleipnr-file-door "$account"
  echo "d /run/sleipnr-files/$project 0750 $project $account" > "/etc/tmpfiles.d/sleipnr-files-$project.conf"
  systemd-tmpfiles --create "/etc/tmpfiles.d/sleipnr-files-$project.conf"
}

# Everything a project runs is started by its account's services, so it is enough to put those in
# the project's network. Without the network they don't start at all.
use_own_network() {
  local project=$1 unit
  unit=user@$(id -u "$project").service
  mkdir -p "/etc/systemd/system/$unit.d"
  cat > "/etc/systemd/system/$unit.d/sleipnr-network.conf" << CONF
[Unit]
Requires=sleipnr-network@$project.service
After=sleipnr-network@$project.service
[Service]
NetworkNamespacePath=/run/netns/$project
BindReadOnlyPaths=/etc/sleipnr/resolve:/run/systemd/resolve
CONF
  systemctl daemon-reload
  systemctl reload-or-restart "sleipnr-network@$project.service"
}

# One file for all projects. %u is the account, so p1's Rex is called dev1-p1 on the tailnet.
# Only the device's owner may connect. Never add an option that lets in anyone else.
configure_rex() {
  local server=$1 folder=/etc/systemd/user/rex.service.d
  mkdir -p "$folder"
  cat > "$folder/sleipnr.conf" << CONF
[Service]
UMask=0077
ExecStart=
ExecStart=/usr/bin/rex server run --log-format text --tailscale --tailscale-hostname $server-%u
CONF
}

# Rex's own "server install" starts it only when somebody connects on the server itself. Starting
# the service at boot as well keeps the project reachable after a pause. A Rex that already runs is
# left alone, because a restart closes its programs. It gets new settings after the next pause.
start_services() {
  local project=$1 account services
  account=$(id -u "$project")
  services=(sudo -H -u "$project" XDG_RUNTIME_DIR="/run/user/$account" systemctl --user --quiet)
  # Gives the account's services their newest rules, and returns once they are ready. Those of a
  # new account are still starting.
  if ! "${services[@]}" is-active rex.service 2> /dev/null; then
    systemctl restart "user@$account.service"
  fi
  "${services[@]}" daemon-reload
  "${services[@]}" enable --now rex.socket rex.service sleipnr-files.socket
}

# Runs as the project's account, so everything it makes belongs to that account.
prepare_home() {
  umask 077
  cd "$HOME"
  mkdir -p .claude .config/sleipnr work
  # Without this, a login could load the Gmail, Drive and Notion connectors of the subscription.
  python3 - << 'PYTHON'
import json
from pathlib import Path

path = Path(".claude/settings.json")
settings = json.loads(path.read_text()) if path.exists() else {}
if settings.get("disableClaudeAiConnectors") is not True:
    path.write_text(json.dumps({**settings, "disableClaudeAiConnectors": True}, indent=2) + "\n")
PYTHON
  # Lets Rex show what Claude is doing, and bring a conversation back after the server paused.
  REX_AUTOSTART=0 rex skill setup --agent claude
  if ! grep -qs sleipnr/claude.env .bashrc; then
    cat >> .bashrc << 'BASHRC'

# Sleipnr: use the project's own Claude token, never an API key.
[ ! -f ~/.config/sleipnr/claude.env ] || . ~/.config/sleipnr/claude.env
unset ANTHROPIC_API_KEY
BASHRC
  fi
}

add_project() {
  local project=$1
  id "$project" > /dev/null 2>&1 || sleipnr-add-project "$project"
  runuser -u "$project" -- env HOME="/home/$project" \
    bash -euo pipefail -c "$(declare -f prepare_home); prepare_home"
  add_file_account "$project"
  use_own_network "$project"
  start_services "$project"
  echo "Project account $project is ready."
}

main() {
  local server=$1 project
  shift
  work=/var/lib/sleipnr/setup
  install -d -m 0700 "$work"
  export GNUPGHOME=$work

  cloud-init status --wait > /dev/null
  install_software
  turn_off_ssh
  turn_off_amazon_agent
  install_idle_check
  install_claude_login
  hide_programs
  install_networks
  install_file_exchange
  configure_rex "$server"
  for project in "$@"; do add_project "$project"; done
  # Written last: the wizard takes it as proof that all of the above is done.
  echo "$SETUP_ID" > /etc/sleipnr/setup
}

# The script arrives on standard input. This keeps the commands in it from reading that.
main "$@" < /dev/null
