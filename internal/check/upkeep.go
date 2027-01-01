package check

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const (
	idleSettings = "/etc/sleipnr/idle.conf"
	// After days of sleep, the updates need a few minutes.
	timeForUpdates = 15 * time.Minute
	recently       = 3 * 24 * time.Hour
)

// Of the updates that wait, the server installs these by itself.
var installsItself = regexp.MustCompile(`^(tailscale/|[^ ]+-security)`)

// keepsTemporaryFiles is about space: in memory, a build could fill it.
func (s server) keepsTemporaryFiles(ctx context.Context) error {
	kind, err := s.root.reads(ctx, "stat", "-f", "-c", "%T", "/tmp")
	if err != nil {
		return err
	}
	if strings.TrimSpace(kind) == "tmpfs" {
		return errors.New("/tmp is in memory")
	}
	return nil
}

func (s server) idleCheckWorks(ctx context.Context) error {
	if err := s.startsByItself(ctx, "sleipnr-idle.timer"); err != nil {
		return err
	}
	return s.root.says(ctx, "success", "systemctl", "show", "-p", "Result", "--value", "sleipnr-idle.service")
}

func (s server) startsByItself(ctx context.Context, unit string) error {
	if err := s.root.works(ctx, "systemctl", "is-active", unit); err != nil {
		return err
	}
	return s.root.works(ctx, "systemctl", "is-enabled", unit)
}

func (s server) isInstalled(ctx context.Context, name string) error {
	return s.root.says(ctx, "installed", "dpkg-query", "-W", "-f", "${db:Status-Status}", name)
}

func (s server) updatesItself(ctx context.Context) error {
	settings, err := s.root.reads(ctx, "apt-config", "dump", "--format", "%f=%v%n")
	if err != nil {
		return err
	}
	if err := s.isInstalled(ctx, "unattended-upgrades"); err != nil {
		return err
	}
	return needAll(strings.Split(settings, "\n"),
		"APT::Periodic::Update-Package-Lists=1",
		"APT::Periodic::Unattended-Upgrade=1",
		"Unattended-Upgrade::Origins-Pattern::=site=pkgs.tailscale.com",
	)
}

// canNotHoldUpdates is about the lock that Ubuntu's updates wait for. Whoever can open the file can
// take it, also without the right to write there.
func (s server) canNotHoldUpdates(ctx context.Context, project string) error {
	const lock = "/var/lib/apt/daily_lock"
	if err := s.isThere(lock); err != nil {
		return err
	}
	return s.as(project).isRefused(ctx, "test", "-r", lock)
}

func (s server) updatesSoonAfterAStart(ctx context.Context) error {
	const unit = "apt-daily-upgrade"
	if err := s.startsByItself(ctx, unit+".timer"); err != nil {
		return err
	}
	delay := []string{"systemctl", "show", "-p", "RandomizedDelayUSec", "--value", unit + ".timer"}
	if err := s.root.says(ctx, "5min", delay...); err != nil {
		return err
	}
	// Otherwise it would install what it found before the last sleep.
	first, err := s.root.reads(ctx, "systemctl", "show", "-p", "Wants", "--value", unit+".service")
	if err != nil {
		return err
	}
	return needAll(strings.Fields(first), "apt-daily.service")
}

func (s server) lookedForUpdates() error {
	return s.happenedRecently("/var/lib/apt/periodic/update-success-stamp")
}

// installedUpdates also accepts a new server. It gets its first ones a day later.
func (s server) installedUpdates() error {
	return s.happenedRecently("/var/lib/apt/periodic/upgrade-stamp", "/etc/machine-id")
}

// happenedRecently looks when one of these files last changed. A server that just started had no
// time for it yet.
func (s server) happenedRecently(files ...string) error {
	awake, err := s.awakeFor()
	if err != nil {
		return err
	}
	if awake < timeForUpdates {
		return nil
	}
	for _, path := range files {
		details, err := fs.Stat(s.files, inFiles(path))
		if err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
		if err == nil && time.Since(details.ModTime()) < recently {
			return nil
		}
	}
	return fmt.Errorf("%s is older, or it isn't there", files[0])
}

func (s server) awakeFor() (time.Duration, error) {
	text, err := s.read("/proc/uptime")
	if err != nil {
		return 0, err
	}
	seconds, _, _ := strings.Cut(text, " ")
	awake, err := strconv.ParseFloat(seconds, 64)
	return time.Duration(awake * float64(time.Second)), err
}

// tellVersion is news, and an update is no failure. Ubuntu refreshes its list of versions about
// once a day.
func (s server) tellVersion(ctx context.Context, r *report, name string) {
	current, err := s.root.reads(ctx, "dpkg-query", "-W", "-f", "${Version}", name)
	if err != nil {
		return // the test before this says so already
	}
	known, err := s.root.reads(ctx, "apt-cache", "policy", name)
	if err != nil {
		return
	}
	var newest string
	for line := range strings.Lines(known) {
		if version, isNewest := strings.CutPrefix(strings.TrimSpace(line), "Candidate: "); isNewest {
			newest = version
		}
	}
	switch newest {
	case "":
		r.inform("%s %s is installed", name, current)
	case current:
		r.inform("%s %s is the newest version", name, current)
	default:
		r.inform("%s %s is installed and %s is available: run setup to upgrade", name, current, newest)
	}
}

// tellWaitingUpdates is news too: the updates of today are done, and these came later.
func (s server) tellWaitingUpdates(ctx context.Context, r *report) {
	all, err := s.root.reads(ctx, "apt", "list", "--upgradable")
	if err != nil {
		return
	}
	var waiting []string
	for line := range strings.Lines(all) {
		if installsItself.MatchString(line) {
			name, _, _ := strings.Cut(line, "/")
			waiting = append(waiting, name)
		}
	}
	if len(waiting) > 0 {
		r.inform("the server installs these updates by itself within a day of use: %s", strings.Join(waiting, " "))
	}
}
