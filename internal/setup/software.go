package setup

import (
	"context"
	"errors"
	"fmt"
	"os"
	"slices"
	"strings"
	"syscall"
)

const (
	// The one that Ubuntu's own updates take.
	lockOfUpdates = "/var/lib/apt/daily_lock"
	// For keys that nobody has looked at yet.
	unchecked = "/var/lib/sleipnr/setup/keys"

	amazonAgent = "snap.amazon-ssm-agent.amazon-ssm-agent.service"
)

// source is where packages come from. Its key has to be the one that is named here.
type source struct {
	name        string
	fingerprint string
	key         string
	packages    string
}

var sources = []source{
	{
		name:        "rex",
		fingerprint: "E28636AC71905C6DDE40C1EDFAA6B80F641307A7",
		key:         "https://pkgs.superlogical.com/rex/keys/rex.asc",
		packages:    "https://pkgs.superlogical.com/rex/apt stable main",
	},
	{
		name:        "claude-code",
		fingerprint: "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE",
		key:         "https://downloads.claude.ai/keys/claude-code.asc",
		// The "stable" channel is about a week behind, so it can lack the newest models.
		packages: "https://downloads.claude.ai/claude-code/apt/latest latest main",
	},
}

// keepUpdatesWaiting is there because the server updates itself soon after a start. Two
// installations at once would fail, and a new Tailscale would cut off this setup. Linux gives the
// lock back when this program ends, however it ends.
func (m machine) keepUpdatesWaiting() (lock *os.File, err error) {
	lock, err = os.OpenFile(m.on(lockOfUpdates), os.O_CREATE|os.O_WRONLY, onlyForOwner)
	if err != nil {
		return nil, err
	}
	// Ubuntu lets everyone open this file. A project could take the lock, and keep it from all updates.
	if err := lock.Chmod(onlyForOwner); err != nil {
		return nil, errors.Join(err, lock.Close())
	}
	err = take(lock, syscall.LOCK_EX|syscall.LOCK_NB)
	if errors.Is(err, syscall.EWOULDBLOCK) {
		m.tell("Waiting until the server has updated itself ...")
		err = take(lock, syscall.LOCK_EX)
	}
	if err != nil {
		return nil, errors.Join(err, lock.Close())
	}
	return lock, nil
}

// letUpdatesGo also works if something that an installation started still has the lock.
func letUpdatesGo(lock *os.File) {
	_ = take(lock, syscall.LOCK_UN)
	_ = lock.Close()
}

func take(lock *os.File, how int) error {
	for {
		err := syscall.Flock(int(lock.Fd()), how)
		if !errors.Is(err, syscall.EINTR) {
			return err
		}
	}
}

func (m machine) installSoftware(ctx context.Context, lock *os.File) error {
	for _, one := range sources {
		if err := m.trust(ctx, one); err != nil {
			return err
		}
	}
	if err := m.install("etc/apt/preferences.d/rex", nil); err != nil {
		return err
	}
	if err := m.aptGet(ctx, lock, "update", "-q"); err != nil {
		return err
	}
	// Always the newest release. A maker who withdraws one offers an older version instead.
	if err := m.aptGet(ctx, lock, "install", "-q", "-y", "--allow-downgrades", "rex", "claude-code"); err != nil {
		return err
	}
	return m.does(ctx, "dpkg-query", "-W", "-f", `Installed: ${Package} ${Version}\n`, "rex", "claude-code")
}

// aptGet shares the lock with the command, which goes on for a while if this program is killed. The
// next setup then waits for it. Nothing else gets the lock, least of all what runs as a project.
func (m machine) aptGet(ctx context.Context, lock *os.File, arguments ...string) error {
	running := m.prepare(ctx, slices.Concat([]string{"apt-get"}, arguments))
	running.Stdout, running.Stderr = m.out, m.out
	running.ExtraFiles = []*os.File{lock}
	return m.start(running)
}

func (m machine) trust(ctx context.Context, from source) error {
	if err := m.does(ctx, "install", "-d", "-m", "0700", unchecked); err != nil {
		return err
	}
	defer func() { _ = os.RemoveAll(m.on(unchecked)) }()
	file, keyring := unchecked+"/"+from.name, "/usr/share/keyrings/"+from.name+".gpg"
	// Without the last of these, a connection that is lost for a second would end the setup.
	patiently := []string{"--retry", "3", "--retry-all-errors"}
	if err := m.does(ctx, slices.Concat([]string{"curl", "-fsSL", from.key, "-o", file}, patiently)...); err != nil {
		return err
	}
	gpg := []string{"gpg", "--homedir", unchecked, "--batch"}
	said, err := m.asks(ctx, slices.Concat(gpg, []string{"--show-keys", "--with-colons", file})...)
	if err != nil {
		return err
	}
	if found := fingerprints(said); !slices.Equal(found, []string{from.fingerprint}) {
		return fmt.Errorf("the signing key of %s changed: expected %s, got %q", from.name, from.fingerprint, found)
	}
	if err := m.doesAll(ctx,
		slices.Concat(gpg, []string{"--yes", "--dearmor", "--output", keyring, file}),
		[]string{"chmod", "0644", keyring},
	); err != nil {
		return err
	}
	line := fmt.Sprintf("deb [arch=arm64 signed-by=%s] %s\n", keyring, from.packages)
	return m.write("/etc/apt/sources.list.d/"+from.name+".list", []byte(line), forEveryone)
}

// fingerprints are those of the main keys. Each of them comes in the line after its key, and the
// keys that belong to a main key have lines of their own.
func fingerprints(said string) (found []string) {
	isMain := false
	for line := range strings.Lines(said) {
		fields := strings.Split(strings.TrimSpace(line), ":")
		switch {
		case fields[0] == "pub":
			isMain = true
		case fields[0] == "fpr" && isMain && len(fields) > 9:
			found = append(found, fields[9])
			isMain = false
		}
	}
	return found
}

// closeOtherDoors leaves Tailscale as the only way in.
func (m machine) closeOtherDoors(ctx context.Context) error {
	// The first start turned ordinary SSH off, but cloud-init asks for it again at every start, and
	// only a masked service doesn't start then.
	if err := m.does(ctx, "systemctl", "mask", "-q", "--now", "ssh.socket", "ssh.service"); err != nil {
		return err
	}
	// Amazon's images bring an agent that opens a root terminal for anyone with the full AWS sign-in.
	// A disabled snap has no service left that could start.
	if m.is(ctx, "systemctl", "is-enabled", "-q", amazonAgent) {
		return m.does(ctx, "snap", "disable", "amazon-ssm-agent")
	}
	return nil
}
