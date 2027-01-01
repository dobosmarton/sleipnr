package setup

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"syscall"
	"testing"
	"time"
)

func TestTheSourcesOfPackages(t *testing.T) {
	f := newFakeServer(t)
	f.mustSetUp()
	for name, address := range map[string]string{
		"rex": "https://pkgs.superlogical.com/rex/apt stable main", "claude-code": "https://downloads.claude.ai/claude-code/apt/latest latest main",
	} {
		expected := "deb [arch=arm64 signed-by=/usr/share/keyrings/" + name + ".gpg] " + address + "\n"
		if got := f.read("/etc/apt/sources.list.d/" + name + ".list"); got != expected {
			t.Errorf("got %q", got)
		}
	}
	if f.has(unchecked) {
		t.Error("the downloaded keys are still there")
	}
}

// Whoever has another key could install anything here as root.
func TestAnotherKeyIsNotTrusted(t *testing.T) {
	for name, said := range map[string]string{
		"another":           mainKey(claudeKey),
		"a second one":      mainKey(rexKey) + mainKey(claudeKey),
		"none":              "",
		"only a minor one":  "sub:-:4096\nfpr:::::::::" + rexKey + ":\n",
		"one in other text": "uid:-::::1::A::" + rexKey + "::::::::::0:\n",
	} {
		f := newFakeServer(t)
		f.keys["rex"] = said
		err := f.setUp()
		if err == nil || !strings.Contains(err.Error(), "the signing key of rex changed") {
			t.Errorf("%s: got %v", name, err)
		}
		if f.has("/etc/apt/sources.list.d/rex.list") || f.has(unchecked) {
			t.Errorf("%s: something is left", name)
		}
		for _, command := range f.asked {
			if strings.Contains(command, "--dearmor") || strings.HasPrefix(command, "apt-get") {
				t.Errorf("%s: ran %q", name, command)
			}
		}
	}
}

func TestFingerprintsAreThoseOfMainKeys(t *testing.T) {
	if got := fingerprints(mainKey("A") + mainKey("B")); !slices.Equal(got, []string{"A", "B"}) {
		t.Errorf("got %q", got)
	}
	if got := fingerprints("pub\nfpr:too:short\n\n"); len(got) > 0 {
		t.Errorf("got %q", got)
	}
}

func TestAmazonsAgentIsTurnedOffIfItIsThere(t *testing.T) {
	for _, on := range [][]string{nil, {amazonAgent}} {
		f := newFakeServer(t)
		f.on = on
		f.mustSetUp()
		if isOff := slices.Contains(f.asked, "snap disable amazon-ssm-agent"); isOff != (on != nil) {
			t.Errorf("with %q: %v", on, isOff)
		}
	}
}

func openLock(t *testing.T, f *fakeServer) *os.File {
	t.Helper()
	lock, err := os.OpenFile(filepath.Join(f.disk, lockOfUpdates), os.O_WRONLY, 0)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = lock.Close() })
	return lock
}

func TestUpdatesWaitUntilTheSetupIsOver(t *testing.T) {
	f := newFakeServer(t)
	updates := openLock(t, f)
	looked := 0
	f.before = func(command string) {
		if strings.HasPrefix(command, "cloud-init") {
			return
		}
		looked++
		if err := syscall.Flock(int(updates.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); !errors.Is(err, syscall.EWOULDBLOCK) {
			t.Errorf("an update could start before %q: %v", command, err)
		}
	}
	f.mustSetUp()
	if looked == 0 {
		t.Error("nobody looked")
	}
	if err := syscall.Flock(int(updates.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		t.Errorf("the updates still wait: %v", err)
	}
}

// apt-get goes on if the setup is killed, and the next setup has to wait for it.
func TestOnlyAnInstallationSharesTheLock(t *testing.T) {
	f := newFakeServer(t)
	f.mustSetUp()
	expected := []string{"apt-get update -q", "apt-get install -q -y --allow-downgrades rex claude-code"}
	if !slices.Equal(f.gotLock, expected) {
		t.Errorf("%q got it", f.gotLock)
	}
}

// Whoever can open the file can take the lock, and then the server gets no security updates.
func TestProjectsCantOpenTheLock(t *testing.T) {
	f := newFakeServer(t)
	f.before = func(command string) {
		if !strings.HasPrefix(command, "cloud-init") && f.mode(lockOfUpdates) != onlyForOwner {
			t.Errorf("open for everyone before %q", command)
		}
	}
	f.mustSetUp()
}

func TestTheSetupWaitsForAnUpdate(t *testing.T) {
	f := newFakeServer(t)
	updates := openLock(t, f)
	if err := syscall.Flock(int(updates.Fd()), syscall.LOCK_EX); err != nil {
		t.Fatal(err)
	}
	var isOver atomic.Bool
	f.before = func(command string) {
		if !isOver.Load() && !strings.HasPrefix(command, "cloud-init") {
			t.Errorf("%q ran during the update", command)
		}
	}
	go func() {
		time.Sleep(200 * time.Millisecond)
		isOver.Store(true)
		_ = syscall.Flock(int(updates.Fd()), syscall.LOCK_UN)
	}()
	f.mustSetUp()
	if !strings.HasPrefix(f.out.String(), "Waiting until the server has updated itself ...\n") {
		t.Errorf("says %q", f.out.String())
	}
}
