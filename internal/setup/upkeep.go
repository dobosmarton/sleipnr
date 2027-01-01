package setup

import (
	"context"
	"os"
	"slices"
	"strings"
)

// startUpkeep starts what keeps the server up to date and lets it pause. It also closes what a
// project could use to get around its private network.
func (m machine) startUpkeep(ctx context.Context) error {
	if err := m.countAsInUse(); err != nil {
		return err
	}
	if err := m.knowOwnName(ctx); err != nil {
		return err
	}
	return m.doesAll(ctx,
		[]string{"systemctl", "daemon-reload"},
		[]string{"systemctl", "reload", "dbus.service"},
		[]string{"systemctl", "enable", "-q", "--now", "sleipnr-idle.timer", "apt-daily-upgrade.timer"},
		// The settings say so too, but they only count from Tailscale's next start on. A restart now
		// would cut off this setup, so the wizard does that afterwards. This can't wait for it.
		[]string{"chmod", "0700", "/run/tailscale"},
		// github.sh writes this file for projects that use GitHub. Git doesn't mind if it isn't there,
		// and knows itself whose home that is.
		[]string{"git", "config", "--system", "include.path", "~/.config/sleipnr/git"},
	)
}

// countAsInUse starts the time until the server pauses. Otherwise a new one, which started long ago
// but was never used, would power off at once. This also replaces notes from an older version.
func (m machine) countAsInUse() error {
	text, err := os.ReadFile(m.on("/proc/uptime"))
	if err != nil {
		return err
	}
	uptime, _, _ := strings.Cut(string(text), ".")
	return m.write("/run/sleipnr-idle", []byte(uptime+" 0 "+uptime+" yes\n"), forEveryone)
}

// knowOwnName is for programs that look up the name of the server. The address that projects ask
// for names doesn't know it.
func (m machine) knowOwnName(ctx context.Context) error {
	const hosts = "/etc/hosts"
	name, err := m.asks(ctx, "hostname")
	if err != nil {
		return err
	}
	text, err := os.ReadFile(m.on(hosts))
	if err != nil {
		return err
	}
	for line := range strings.Lines(string(text)) {
		known, _, _ := strings.Cut(line, "#")
		if slices.Contains(strings.Fields(known), name) {
			return nil
		}
	}
	whole := strings.TrimRight(string(text), "\n") + "\n127.0.1.1 " + name + "\n"
	return m.write(hosts, []byte(whole), forEveryone)
}
