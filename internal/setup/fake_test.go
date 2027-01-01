package setup

import (
	"errors"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"testing"
)

const (
	rexKey    = "E28636AC71905C6DDE40C1EDFAA6B80F641307A7"
	claudeKey = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
	newID     = "abc123"
)

var (
	errNo        = errors.New("exit status 1")
	theProjects  = []string{"p1", "p2"}
	onlyQuestion = []string{"id -u ", "systemctl is-enabled ", "sudo -H -u p"}
)

// fakeServer has a disk of its own, and answers commands like a new server. It notes all of them.
type fakeServer struct {
	t        *testing.T
	disk     string
	asked    []string
	accounts []string
	// What gpg says about a downloaded key, by the name of its maker.
	keys map[string]string
	// A command that starts like this fails.
	broken string
	// Services that run, or start with the server.
	on []string
	// Commands that could keep the updates waiting.
	gotLock []string
	// Looks at the server just before a command runs.
	before func(command string)
	out    strings.Builder
}

func newFakeServer(t *testing.T) *fakeServer {
	t.Helper()
	f := &fakeServer{
		t: t, disk: t.TempDir(), before: func(string) {},
		keys: map[string]string{"rex": mainKey(rexKey), "claude-code": mainKey(claudeKey)},
	}
	f.put("/proc/uptime", "3600.12 0.00\n")
	f.put("/etc/hosts", "127.0.0.1 localhost\n")
	f.put("/var/lib/apt/daily_lock", "")
	f.put("/run/tailscale/tailscaled.sock", "")
	f.put("/program", "the program")
	return f
}

// mainKey is how gpg describes one, with a second key that belongs to it.
func mainKey(fingerprint string) string {
	return "pub:-:4096:1:AAAA:1:::-:::scESC::::::23::0:\nfpr:::::::::" + fingerprint + ":\n" +
		"uid:-::::1::A::Maker::::::::::0:\nsub:-:4096:1:BBBB:1:::::::e::::::23:\nfpr:::::::::0123456789:\n"
}

func (f *fakeServer) put(path, text string) {
	f.t.Helper()
	place := filepath.Join(f.disk, path)
	if err := errors.Join(os.MkdirAll(filepath.Dir(place), 0o755), os.WriteFile(place, []byte(text), 0o644)); err != nil {
		f.t.Fatal(err)
	}
}

func (f *fakeServer) read(path string) string {
	f.t.Helper()
	text, err := os.ReadFile(filepath.Join(f.disk, path))
	if err != nil {
		f.t.Fatal(err)
	}
	return string(text)
}

func (f *fakeServer) has(path string) bool {
	_, err := os.Stat(filepath.Join(f.disk, path))
	return err == nil
}

func (f *fakeServer) mode(path string) fs.FileMode {
	f.t.Helper()
	found, err := os.Stat(filepath.Join(f.disk, path))
	if err != nil {
		f.t.Fatal(err)
	}
	return found.Mode().Perm()
}

func (f *fakeServer) setUp() error {
	f.t.Helper()
	m := machine{run: f.run, disk: f.disk, out: &f.out}
	return m.setUp(f.t.Context(), Order{newID, "dev1", theProjects, filepath.Join(f.disk, "program")})
}

func (f *fakeServer) mustSetUp() {
	f.t.Helper()
	if err := f.setUp(); err != nil {
		f.t.Fatal(err)
	}
}

func (f *fakeServer) run(command *exec.Cmd) error {
	line := strings.Join(command.Args, " ")
	f.before(line)
	f.asked = append(f.asked, line)
	for _, file := range command.ExtraFiles {
		f.gotLock = append(f.gotLock, line)
		f.keepOpen(file)
	}
	if f.broken != "" && strings.HasPrefix(line, f.broken) {
		return errNo
	}
	last := command.Args[len(command.Args)-1]
	switch name := command.Args[0]; {
	case name == "id":
		return f.identify(command.Stdout, last)
	case name == "useradd" || name == "sleipnr-add-project":
		f.accounts = append(f.accounts, last)
	case name == "hostname":
		return say(command.Stdout, "dev1")
	case name == "gpg" && slices.Contains(command.Args, "--show-keys"):
		return say(command.Stdout, f.keys[filepath.Base(last)])
	case slices.Contains(command.Args, "is-enabled") || slices.Contains(command.Args, "is-active"):
		if !slices.Contains(f.on, last) {
			return errNo
		}
	case name == "install":
		return os.MkdirAll(filepath.Join(f.disk, last), 0o755)
	}
	return nil
}

// keepOpen is what a program does that a command started, and that goes on after it.
func (f *fakeServer) keepOpen(file *os.File) {
	f.t.Helper()
	another, err := syscall.Dup(int(file.Fd()))
	if err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = syscall.Close(another) })
}

func (f *fakeServer) identify(out io.Writer, account string) error {
	number := slices.Index(f.accounts, account)
	if number < 0 {
		return errNo
	}
	return say(out, strconv.Itoa(1001+number))
}

func say(out io.Writer, text string) error {
	_, err := io.WriteString(out, text+"\n")
	return err
}

// position is when a command ran, among all of them.
func (f *fakeServer) position(start string) int {
	f.t.Helper()
	found := slices.IndexFunc(f.asked, func(one string) bool { return strings.HasPrefix(one, start) })
	if found < 0 {
		f.t.Fatalf("nobody ran %q", start)
	}
	return found
}

// files are all that the setup wrote, by their path on the server.
func (f *fakeServer) files() map[string]string {
	f.t.Helper()
	found := map[string]string{}
	err := filepath.WalkDir(f.disk, func(path string, entry fs.DirEntry, err error) error {
		if err == nil && !entry.IsDir() {
			name := strings.TrimPrefix(path, f.disk)
			found[name] = f.read(name)
		}
		return err
	})
	if err != nil {
		f.t.Fatal(err)
	}
	return found
}

// settings are the lines of a file for systemd, without what is only for people.
func (f *fakeServer) settings(path string) (found []string) {
	f.t.Helper()
	for line := range strings.Lines(f.read(path)) {
		if line = strings.TrimSpace(line); line != "" && !strings.HasPrefix(line, "#") {
			found = append(found, line)
		}
	}
	return found
}
