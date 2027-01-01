package setup

import (
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestTheFirstSetup(t *testing.T) {
	f := newFakeServer(t)
	f.mustSetUp()
	if expected := []string{"p1", "p1-files", "p1-github", "p2", "p2-files", "p2-github"}; !slices.Equal(f.accounts, expected) {
		t.Errorf("got the accounts %q", f.accounts)
	}
	if got := f.read(proof); got != newID+"\n" {
		t.Errorf("the proof is %q", got)
	}
	if got := f.read(installedProgram); got != "the program" || f.mode(installedProgram) != forRunning {
		t.Errorf("installed %q with %o", got, f.mode(installedProgram))
	}
	for _, project := range theProjects {
		if !strings.Contains(f.out.String(), "Project account "+project+" is ready.\n") {
			t.Errorf("says %q", f.out.String())
		}
	}
}

func TestASecondSetupAddsNoAccount(t *testing.T) {
	f := newFakeServer(t)
	f.mustSetUp()
	first := f.files()
	f.asked = nil
	f.mustSetUp()
	for _, command := range f.asked {
		if strings.HasPrefix(command, "useradd") || strings.HasPrefix(command, "sleipnr-add-project") {
			t.Errorf("ran %q again", command)
		}
	}
	for path, text := range f.files() {
		if first[path] != text {
			t.Errorf("%s changed", path)
		}
	}
}

// The wizard would otherwise believe that everything is there.
func TestAnyCommandThatFailsStopsTheSetup(t *testing.T) {
	healthy := newFakeServer(t)
	healthy.on = []string{amazonAgent}
	healthy.mustSetUp()
	for _, command := range healthy.asked {
		if slices.ContainsFunc(onlyQuestion, func(start string) bool { return strings.HasPrefix(command, start) }) {
			continue
		}
		f := newFakeServer(t)
		f.on = []string{amazonAgent}
		f.broken = command
		if err := f.setUp(); err == nil || !strings.Contains(err.Error(), command) {
			t.Errorf("%q failed, and the setup says %v", command, err)
		}
		if f.has(proof) || f.asked[len(f.asked)-1] != command {
			t.Errorf("%q failed, and the setup went on", command)
		}
	}
}

func TestTheServicesOfAProjectHaveToStart(t *testing.T) {
	for _, action := range []string{"daemon-reload", "enable"} {
		f := newFakeServer(t)
		f.broken = "sudo -H -u p2 XDG_RUNTIME_DIR=/run/user/1004 systemctl --user --quiet " + action
		if err := f.setUp(); err == nil || !strings.HasPrefix(err.Error(), "p2: ") || f.has(proof) {
			t.Errorf("without %s, got %v", action, err)
		}
	}
}

func TestWhatRootDoes(t *testing.T) {
	f := newFakeServer(t)
	f.mustSetUp()
	for _, command := range []string{
		"systemctl enable -q --now sleipnr-idle.timer apt-daily-upgrade.timer",
		"systemctl reload dbus.service",
		"git config --system include.path ~/.config/sleipnr/git",
		// With the rights of the project.
		"runuser -u p2 -- env HOME=/home/p2 " + installedProgram + " prepare-home",
		"useradd --system --user-group --no-create-home --home-dir " + library + "/empty --shell /usr/local/bin/sleipnr-file-door p2-files",
		"useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin p2-github",
		// The gatekeeper reads the keys, and can't change them. What it knows is only for itself.
		"install -d -m 0750 -g p2-github /etc/sleipnr/github/p2",
		"install -d -m 0700 -o p2-github -g p2-github /var/lib/sleipnr/github/p2",
		"systemctl enable -q sleipnr-github-p2.socket",
		"sudo -H -u p2 XDG_RUNTIME_DIR=/run/user/1004 systemctl --user --quiet enable --now rex.socket rex.service sleipnr-files.socket",
	} {
		if !slices.Contains(f.asked, command) {
			t.Errorf("nobody ran %q, only\n%s", command, strings.Join(f.asked, "\n"))
		}
	}
}

// Otherwise it would start the older ones.
func TestSystemdKnowsEveryFileBeforeItStartsSomething(t *testing.T) {
	f := newFakeServer(t)
	known, looked := map[string]string{}, 0
	f.before = func(command string) {
		switch action := strings.TrimPrefix(command, "systemctl "); {
		case action == "daemon-reload":
			known = f.files()
		case strings.HasPrefix(action, "enable"), strings.HasPrefix(action, "restart"), strings.HasPrefix(action, "reload-or-restart"):
			looked++
			for path := range f.files() {
				if _, isKnown := known[path]; !isKnown && strings.HasPrefix(path, "/etc/systemd/system/") {
					t.Errorf("%q runs before systemd knows %s", command, path)
				}
			}
		}
	}
	f.mustSetUp()
	if looked < 7 {
		t.Errorf("looked only %d times", looked)
	}
}

// What another command needs has to be there before it runs.
func TestTheOrder(t *testing.T) {
	needs := map[string][]string{
		"apt-get install":                  {"/etc/apt/preferences.d/rex", "/etc/apt/sources.list.d/rex.list", "/etc/apt/sources.list.d/claude-code.list"},
		"systemctl daemon-reload":          {"/etc/systemd/system/sleipnr-idle.timer", "/etc/systemd/system/sleipnr-network@.service"},
		"systemctl reload dbus.service":    {"/etc/dbus-1/system.d/sleipnr.conf"},
		"systemctl enable -q --now sleip":  {"/run/sleipnr-idle", "/etc/sleipnr/idle.conf", "/usr/local/sbin/sleipnr-idle"},
		"useradd":                          {"/usr/local/bin/sleipnr-file-door", library + "/empty"},
		"runuser -u p1":                    {installedProgram},
		"systemd-tmpfiles --create":        {"/etc/tmpfiles.d/sleipnr-files-p1.conf"},
		"systemctl restart sleipnr-github": {"/etc/systemd/system/sleipnr-github-p1.socket", "/etc/systemd/system/sleipnr-github-p1@.service"},
		"systemctl restart user@1001":      {"/etc/systemd/system/user@1001.service.d/sleipnr-network.conf", "/etc/systemd/user/rex.service.d/sleipnr.conf", "/etc/systemd/user/sleipnr-files.socket"},
	}
	f := newFakeServer(t)
	f.before = func(command string) {
		for start, paths := range needs {
			if !strings.HasPrefix(command, start) {
				continue
			}
			for _, path := range paths {
				if !f.has(path) {
					t.Errorf("%q runs before %s is there", command, path)
				}
			}
		}
	}
	f.mustSetUp()
	for _, pair := range [][2]string{
		{"cloud-init status --wait", "curl"},
		{"apt-get update", "apt-get install"},
		{"systemctl mask -q --now ssh.socket ssh.service", "sleipnr-add-project"},
		// A new project could use the server's Tailscale until the next start.
		{"chmod 0700 /run/tailscale", "sleipnr-add-project"},
		{"useradd --system --user-group --no-create-home --home-dir " + library + "/empty", "systemd-tmpfiles"},
		{"systemctl restart sleipnr-github-p1.socket", "systemctl restart user@1001"},
		{"systemctl reload-or-restart sleipnr-network@p1", "systemctl restart user@1001"},
		{"systemctl restart user@1001", "sudo -H -u p1 XDG_RUNTIME_DIR=/run/user/1001 systemctl --user --quiet enable"},
	} {
		if f.position(pair[0]) > f.position(pair[1]) {
			t.Errorf("%q runs after %q", pair[0], pair[1])
		}
	}
}

// Otherwise the programs in it would close.
func TestARexThatRunsIsLeftAlone(t *testing.T) {
	f := newFakeServer(t)
	f.on = []string{"rex.service"}
	f.mustSetUp()
	for _, command := range f.asked {
		if strings.HasPrefix(command, "systemctl restart user@") {
			t.Errorf("ran %q", command)
		}
	}
}

func TestOnlyRealNamesAreSetUp(t *testing.T) {
	for _, order := range []Order{
		{Server: "dev1/../x", Projects: theProjects},
		{Server: "", Projects: theProjects},
		{Server: "dev1\n", Projects: theProjects},
		{Server: "dev1", Projects: []string{"p1", "root"}},
		{Server: "dev1", Projects: []string{"p0"}},
		{Server: "dev1", Projects: []string{"p1\n"}},
		{Server: "dev1", Projects: []string{"../p1"}},
	} {
		f := newFakeServer(t)
		order.Program = filepath.Join(f.disk, "program")
		if err := (machine{run: f.run, disk: f.disk, out: &f.out}).setUp(t.Context(), order); err == nil || len(f.asked) > 0 {
			t.Errorf("%+v: got %v after %q", order, err, f.asked)
		}
	}
}

func TestRootIsNoProject(t *testing.T) {
	f := newFakeServer(t)
	m := machine{disk: f.disk, out: &f.out, run: func(command *exec.Cmd) error {
		if command.Args[0] == "id" {
			return say(command.Stdout, "0")
		}
		return f.run(command)
	}}
	if err := m.setUpProject(t.Context(), "p1"); err == nil || len(f.asked) > 0 {
		t.Errorf("got %v after %q", err, f.asked)
	}
}
