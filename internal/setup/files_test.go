package setup

import (
	"encoding/json/v2"
	"io/fs"
	"maps"
	"path"
	"regexp"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/infra"
)

const gatekeeperUnit = "/etc/systemd/system/sleipnr-github-p1@.service"

func serverAfterSetup(t *testing.T) *fakeServer {
	t.Helper()
	f := newFakeServer(t)
	f.mustSetUp()
	return f
}

func TestEveryScriptHasItsPlace(t *testing.T) {
	var brought []string
	err := fs.WalkDir(infra.ForServer, ".", func(name string, entry fs.DirEntry, err error) error {
		if !entry.IsDir() {
			brought = append(brought, name)
		}
		return err
	})
	if expected := slices.Sorted(maps.Keys(scripts)); err != nil || !slices.Equal(brought, expected) {
		t.Errorf("got %q and %v, but there are places for %q", brought, err, expected)
	}
}

func TestEveryDetailIsFilledIn(t *testing.T) {
	for name, text := range serverAfterSetup(t).files() {
		isScript := slices.Contains(slices.Collect(maps.Values(scripts)), name)
		if !isScript && (strings.Contains(text, "{{") || strings.Contains(text, "<no value>")) {
			t.Errorf("%s has an open detail", name)
		}
	}
	m := machine{disk: t.TempDir()}
	if err := m.install("etc/systemd/user/rex.service.d/sleipnr.conf", map[string]string{}); err == nil {
		t.Error("nobody notices a detail that is missing")
	}
}

func TestProgramsCanBeStarted(t *testing.T) {
	f := serverAfterSetup(t)
	for name, text := range f.files() {
		if !strings.HasPrefix(name, "/usr/local/") {
			continue
		}
		isProgram := name == installedProgram || strings.Contains(path.Dir(name), "bin")
		if isProgram != (f.mode(name) == forRunning) || (!isProgram && f.mode(name) != forEveryone) {
			t.Errorf("%s has the mode %o", name, f.mode(name))
		}
		if isProgram && name != installedProgram && !strings.HasPrefix(text, "#!/") {
			t.Errorf("%s doesn't say what runs it", name)
		}
	}
}

// A wrong path would only fail on the server, and some of them without a word.
func TestEverythingOfOursThatAFileNamesIsThere(t *testing.T) {
	f := serverAfterSetup(t)
	ours := regexp.MustCompile(`/usr/local/[\w./-]+`)
	for name := range f.files() {
		if !strings.HasPrefix(name, "/etc/systemd/") && !strings.HasPrefix(name, "/usr/local/bin/") {
			continue
		}
		for _, line := range f.settings(name) {
			for _, place := range ours.FindAllString(line, -1) {
				if !f.has(place) {
					t.Errorf("%s names %s", name, place)
				}
			}
		}
	}
}

// D-Bus ignores the whole file if a rule names a member but no interface.
func TestEveryRuleForDBusNamesAnInterface(t *testing.T) {
	rules := 0
	for line := range strings.Lines(serverAfterSetup(t).read("/etc/dbus-1/system.d/sleipnr.conf")) {
		if strings.Contains(line, "<deny ") {
			rules++
			if !strings.Contains(line, "send_interface=") {
				t.Errorf("got %q", line)
			}
		}
	}
	if rules != 7 {
		t.Errorf("there are %d rules", rules)
	}
}

// Every maker on this list can install programs here as root, at any time.
func TestOnlyTailscaleUpdatesItselfBesidesUbuntu(t *testing.T) {
	var makers []string
	for line := range strings.Lines(serverAfterSetup(t).read("/etc/apt/apt.conf.d/60sleipnr")) {
		if strings.HasPrefix(line, "Unattended-Upgrade::") {
			makers = append(makers, line)
		}
	}
	if !slices.Equal(makers, []string{"Unattended-Upgrade::Origins-Pattern:: \"site=pkgs.tailscale.com\";\n"}) {
		t.Errorf("got %q", makers)
	}
}

func TestTheUpdatesComeSoonAfterAStart(t *testing.T) {
	f := serverAfterSetup(t)
	timer := f.settings("/etc/systemd/system/apt-daily-upgrade.timer.d/sleipnr.conf")
	if !slices.Equal(timer, []string{"[Timer]", "RandomizedDelaySec=5min"}) {
		t.Errorf("got %q", timer)
	}
	if !slices.Contains(f.settings("/etc/sleipnr/idle.conf"), "UNUSED_MINUTES=15") {
		t.Error("a start that nobody uses could be too short for them")
	}
	service := f.settings("/etc/systemd/system/apt-daily-upgrade.service.d/sleipnr.conf")
	if !slices.Contains(service, "Wants=apt-daily.service") || !slices.Contains(service, "After=apt-daily.service") {
		t.Errorf("they are installed before anyone looks for them: %q", service)
	}
}

func TestWhatKeepsProjectsApart(t *testing.T) {
	f := serverAfterSetup(t)
	for path, expected := range map[string][]string{
		"/etc/systemd/system/user@.service.d/sleipnr.conf": {"[Service]", "ProtectProc=invisible"},
		// Copied files and tunnels pass by the login program of an account.
		"/etc/systemd/system/tailscaled.service.d/sleipnr.conf": {
			"[Service]", "RuntimeDirectoryMode=0700", "Environment=TS_SSH_DISABLE_SFTP=true TS_SSH_DISABLE_FORWARDING=true",
		},
		// cron runs programs outside of a project's network.
		"/etc/cron.allow":                       {"root", "ubuntu"},
		"/etc/tmpfiles.d/sleipnr-files-p1.conf": {"d /run/sleipnr-files/p1 0750 p1 p1-files"},
	} {
		if got := f.settings(path); !slices.Equal(got, expected) {
			t.Errorf("%s has %q", path, got)
		}
	}
	exchange := f.settings("/etc/systemd/user/sleipnr-files@.service")
	if !slices.Contains(exchange, "UMask=0077") {
		t.Errorf("everyone can read what the Mac sends: %q", exchange)
	}
	if !slices.Contains(exchange, "ExecStart="+installedProgram+" exchange-files %h/work /etc/sleipnr/files/%u.json") {
		t.Errorf("the exchange works on something else: %q", exchange)
	}
}

// It is the shell of an account that works without the person's confirmation.
func TestTheFileDoorIgnoresEveryCommand(t *testing.T) {
	door := serverAfterSetup(t).settings("/usr/local/bin/sleipnr-file-door")
	if !slices.Equal(door, []string{"exec " + installedProgram + " file-door"}) {
		t.Errorf("got %q", door)
	}
}

// The server replaces the file itself after a start, which would undo ours.
func TestProjectsGetNameServersFromAFolder(t *testing.T) {
	unit := serverAfterSetup(t).settings("/etc/systemd/system/user@1001.service.d/sleipnr-network.conf")
	for _, line := range []string{
		"BindReadOnlyPaths=/etc/sleipnr/resolve:/run/systemd/resolve",
		"NetworkNamespacePath=/run/netns/p1", "Requires=sleipnr-network@p1.service", "After=sleipnr-network@p1.service",
	} {
		if !slices.Contains(unit, line) {
			t.Errorf("%q is missing in %q", line, unit)
		}
	}
}

// pathsOf are the ones in the settings with these names, without the sign for "if it is there".
func pathsOf(unit []string, names ...string) (found []string) {
	for _, line := range unit {
		name, value, _ := strings.Cut(line, "=")
		if slices.Contains(names, name) {
			for one := range strings.FieldsSeq(value) {
				found = append(found, strings.TrimPrefix(one, "-"))
			}
		}
	}
	return found
}

// It may read every file that it sees, so the list must never have more than it needs.
func TestTheGatekeeperSeesOnlyWhatIsListed(t *testing.T) {
	unit := serverAfterSetup(t).settings(gatekeeperUnit)
	expected := []string{
		"/usr", "/bin", "/lib", "/dev/null", "/dev/urandom",
		"/etc/passwd", "/etc/group", "/etc/ssl/openssl.cnf", "/etc/ssl/certs",
		// systemd follows links, so the server's resolv.conf would bring its localhost.
		"/etc/nsswitch.conf", "/etc/sleipnr/resolve/stub-resolv.conf:/etc/resolv.conf",
		"/etc/sleipnr/github/p1", "/etc/sleipnr/files/p1.json", "/home/p1/work",
		"/var/lib/sleipnr/github/p1",
	}
	if seen := pathsOf(unit, "BindReadOnlyPaths", "BindPaths"); !slices.Equal(seen, expected) {
		t.Errorf("got %q", seen)
	}
	if writes := pathsOf(unit, "BindPaths"); !slices.Equal(writes, []string{"/var/lib/sleipnr/github/p1"}) {
		t.Errorf("it may change %q", writes)
	}
}

func TestTheGatekeeperHasNoWayAroundTheList(t *testing.T) {
	f := serverAfterSetup(t)
	unit := f.settings(gatekeeperUnit)
	for _, line := range []string{
		"User=p1-github", "TemporaryFileSystem=/:ro", "DevicePolicy=closed", "NoNewPrivileges=yes", "RestrictNamespaces=yes",
		"CapabilityBoundingSet=CAP_DAC_READ_SEARCH", "SystemCallFilter=@system-service", "SystemCallFilter=~open_by_handle_at",
		"IPAddressDeny=localhost link-local multicast 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10 fc00::/7",
		"IPAddressAllow=169.254.169.253",
	} {
		if !slices.Contains(unit, line) {
			t.Errorf("%q is missing", line)
		}
	}
	if servers := f.settings("/etc/sleipnr/resolve/stub-resolv.conf"); !slices.Equal(servers, []string{"nameserver 169.254.169.253"}) {
		t.Errorf("it asks %q for names", servers)
	}
}

func TestOnlyItsProjectReachesAGatekeeper(t *testing.T) {
	socket := serverAfterSetup(t).settings("/etc/systemd/system/sleipnr-github-p2.socket")
	for _, line := range []string{"ListenStream=/run/sleipnr-github/p2/gate", "SocketGroup=p2", "SocketMode=0660"} {
		if !slices.Contains(socket, line) {
			t.Errorf("%q is missing in %q", line, socket)
		}
	}
}

func TestTheGatekeeperKnowsItsPlaces(t *testing.T) {
	var got map[string]string
	if err := json.Unmarshal([]byte(serverAfterSetup(t).read("/etc/sleipnr/github/p2/settings.json")), &got); err != nil {
		t.Fatal(err)
	}
	expected := map[string]string{
		"github": "https://github.com", "api": "https://api.github.com",
		"state": "/var/lib/sleipnr/github/p2", "keys": "/etc/sleipnr/github/p2/keys",
		"work": "/home/p2/work", "shared_list": "/etc/sleipnr/files/p2.json",
		"repositories": "/etc/sleipnr/github/p2/repositories.json",
	}
	if !maps.Equal(got, expected) {
		t.Errorf("got %q", got)
	}
}

func TestRexAdmitsOnlyItsOwner(t *testing.T) {
	unit := serverAfterSetup(t).settings("/etc/systemd/user/rex.service.d/sleipnr.conf")
	expected := []string{
		"[Service]", "UMask=0077", "ExecStart=",
		"ExecStart=/usr/bin/rex server run --log-format text --tailscale --tailscale-hostname dev1-%u",
	}
	if !slices.Equal(unit, expected) {
		t.Errorf("got %q", unit)
	}
}
