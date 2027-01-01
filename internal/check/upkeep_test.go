package check

import (
	"slices"
	"testing"
	"time"
)

func TestWhenUpdatesLastHappened(t *testing.T) {
	const looked, installed = "var/lib/apt/periodic/update-success-stamp", "var/lib/apt/periodic/upgrade-stamp"
	day := 24 * time.Hour
	for _, one := range []struct {
		name   string
		uptime string
		ago    time.Duration
		passes bool
	}{
		{"two days ago", "3600.12 0.00", 2 * day, true},
		{"four days ago", "3600.12 0.00", 4 * day, false},
		{"after a long sleep, 14 minutes after the start", "899.99 0.00", 10 * day, true},
		{"after a long sleep, 15 minutes after the start", "900.00 0.00", 10 * day, false},
		{"nobody knows when it started", "soon", 0, false},
	} {
		f := newFakeServer(t)
		f.write("proc/uptime", one.uptime)
		for _, path := range []string{looked, installed} {
			f.files[path].ModTime = time.Now().Add(-one.ago)
		}
		s := server{files: f.files}
		for number, err := range []error{s.lookedForUpdates(), s.installedUpdates()} {
			if (err == nil) != one.passes {
				t.Errorf("%s, test %d: got %v", one.name, number+1, err)
			}
		}
	}
}

func TestANewServerHadNoUpdatesYet(t *testing.T) {
	f := newFakeServer(t)
	delete(f.files, "var/lib/apt/periodic/upgrade-stamp")
	f.files["etc/machine-id"].ModTime = time.Now().Add(-24 * time.Hour)
	if err := (server{files: f.files}).installedUpdates(); err != nil {
		t.Errorf("got %v", err)
	}
}

func TestOnlyUpdatesThatInstallThemselvesAreAnnounced(t *testing.T) {
	f := newFakeServer(t)
	says("root: apt list --upgradable", `Listing...
curl/resolute-updates,resolute-security 8.2 arm64 [upgradable from: 8.1]
linux-perf/resolute-updates 7.1 arm64 [upgradable from: 7.0]
rex/stable 1.1 arm64 [upgradable from: 1.0]
tailscale/resolute 1.108 arm64 [upgradable from: 1.106]`)(f)
	lines, err := f.check()
	expected := "the server installs these updates by itself within a day of use: curl tailscale"
	if err != nil || !slices.Contains(lines["info"], expected) {
		t.Errorf("got %v, %q", err, lines["info"])
	}
}

func TestAnUpdateIsNewsAndNoFailure(t *testing.T) {
	for policy, expected := range map[string]string{
		"rex:\n  Installed: 1.0\n  Candidate: 1.1\n": "rex 1.0 is installed and 1.1 is available: run setup to upgrade",
		"rex:\n  Installed: 1.0\n  Candidate: 1.0\n": "rex 1.0 is the newest version",
		"": "rex 1.0 is installed",
	} {
		f := newFakeServer(t)
		f.answers["root: dpkg-query -W -f ${Version} rex"] = answer{said: "1.0"}
		says("root: apt-cache policy rex", policy)(f)
		lines, err := f.check()
		if err != nil || !slices.Contains(lines["info"], expected) {
			t.Errorf("got %v, %q", err, lines["info"])
		}
	}
}
