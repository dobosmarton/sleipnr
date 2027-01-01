package check

import (
	"maps"
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"
)

// wrong is one way to break a server.
type wrong func(*fakeServer)

func says(key, text string) wrong {
	return func(f *fakeServer) { f.answers[key] = answer{said: text + "\n"} }
}

func works(key string) wrong { return says(key, "") }

func isRefused(key string) wrong {
	return func(f *fakeServer) { f.answers[key] = answer{complained: "no\n", code: 1} }
}

func opens(key string) wrong  { return func(f *fakeServer) { f.open[key] = true } }
func closes(key string) wrong { return func(f *fakeServer) { f.open[key] = false } }

func has(path, contents string) wrong {
	return func(f *fakeServer) { f.write(path, contents) }
}

func isOld(path string) wrong {
	return func(f *fakeServer) { f.files[path].ModTime = time.Now().Add(-4 * 24 * time.Hour) }
}

func isMissing(path string) wrong { return func(f *fakeServer) { delete(f.files, path) } }

// waysToFail has at least one for each test, by what the test is called. Those of p2 are the same
// as those of p1.
var waysToFail = map[string][]wrong{
	"the first setup finished":        {says("root: cloud-init status", "status: running")},
	"temporary files are on the disk": {says("root: stat -f -c %T /tmp", "tmpfs")},
	"the idle check runs": {
		isRefused("root: systemctl is-active sleipnr-idle.timer"),
		isRefused("root: systemctl is-enabled sleipnr-idle.timer"),
		says("root: systemctl show -p Result --value sleipnr-idle.service", "exit-code"),
	},
	"the server pauses after 60 idle minutes":        {has("etc/sleipnr/idle.conf", "IDLE_MINUTES=600\nUNUSED_MINUTES=15\n")},
	"a start that nobody uses ends after 15 minutes": {has("etc/sleipnr/idle.conf", "IDLE_MINUTES=60\n#UNUSED_MINUTES=15\n")},
	"nothing keeps the server on":                    {has("etc/sleipnr/keep-on", "")},
	"the server updates itself, Tailscale included": {
		says("root: dpkg-query -W -f ${db:Status-Status} unattended-upgrades", "config-files"),
		says("root: apt-config dump --format %f=%v%n", ""),
		withoutSetting("APT::Periodic::Update-Package-Lists=1"),
		withoutSetting("APT::Periodic::Unattended-Upgrade=1"),
		withoutSetting("Unattended-Upgrade::Origins-Pattern::=site=pkgs.tailscale.com"),
	},
	"the updates come soon after a start": {
		isRefused("root: systemctl is-active apt-daily-upgrade.timer"),
		isRefused("root: systemctl is-enabled apt-daily-upgrade.timer"),
		says("root: systemctl show -p RandomizedDelayUSec --value apt-daily-upgrade.timer", "1h"),
		says("root: systemctl show -p Wants --value apt-daily-upgrade.service", "my-apt-daily.service"),
	},
	"it looked for updates in the last 3 days, unless it just started": {
		isOld("var/lib/apt/periodic/update-success-stamp"),
	},
	"its updates worked in the last 3 days, unless it just started or is new": {
		isOld("var/lib/apt/periodic/upgrade-stamp"),
	},
	"ordinary SSH is off (ssh.socket)":         {says("root: systemctl is-active ssh.socket", "active")},
	"ordinary SSH is off (ssh.service)":        {says("root: systemctl is-active ssh.service", "active")},
	"nothing can start it again (ssh.socket)":  {says("root: systemctl is-enabled ssh.socket", "disabled")},
	"nothing can start it again (ssh.service)": {says("root: systemctl is-enabled ssh.service", "disabled")},
	"Amazon's agent can't open terminals here": {
		says("root: pgrep -u root -f ^/snap/amazon-ssm-agent/", "77"),
		works("root: systemctl is-enabled snap.amazon-ssm-agent.amazon-ssm-agent.service"),
	},
	"only Tailscale accepts connections": {
		says("root: ss -Htlnp", ""),
		func(f *fakeServer) { f.answers["root: ss -Htlnp"] = answer{} },
		says("root: ss -Htlnp", `LISTEN 0 4096 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=1,fd=2))`),
		says("root: ss -Htlnp", `LISTEN 0 4096 [::]:80 [::]:* users:(("127.0.0.1:80 x",pid=1,fd=2))`),
		says("root: ss -Htlnp", "LISTEN 0 4096 *:8080"),
	},
	"SSH opens no tunnels and copies no files": {
		has("proc/50/environ", "TS_SSH_DISABLE_SFTP=true\x00"),
		has("proc/50/environ", "TS_SSH_DISABLE_FORWARDING=true\x00TS_SSH_DISABLE_SFTP=false\x00"),
		says("root: systemctl show -p MainPID --value tailscaled.service", "0"),
	},
	"the server has no AWS credentials": {
		func(f *fakeServer) { f.aws["GET"] = http.StatusOK },
		func(f *fakeServer) { f.aws["PUT"] = http.StatusForbidden },
		func(f *fakeServer) { delete(f.aws, "PUT") },
		func(f *fakeServer) { delete(f.aws, "GET") },
	},
	"the server can't reach the Mac": {opens("root: " + macAddress), closes("root: pkgs.tailscale.com")},
	"no project reaches the server's own ports": {
		opens("in p1: 10.0.0.5"), opens("in p2: 100.64.0.5"), closes("root: 100.64.0.5"),
	},
	"the gatekeepers' network can be closed": {
		opens("in a closed unit: pkgs.tailscale.com"), closes("in a unit: pkgs.tailscale.com"),
	},
	"rex is installed":                                    {says("root: dpkg-query -W -f ${db:Status-Status} rex", "config-files")},
	"claude-code is installed":                            {says("root: dpkg-query -W -f ${db:Status-Status} claude-code", "")},
	"Rex's shared mode is off (rex.service)":              {works("root: systemctl is-enabled rex.service")},
	"Rex's shared mode is off (rex.socket)":               {works("root: systemctl is-enabled rex.socket")},
	"Rex's shared mode is off (rex-login-server.service)": {works("root: systemctl is-enabled rex-login-server.service")},
	"Rex's shared mode is off (rex-login-server.socket)":  {works("root: systemctl is-enabled rex-login-server.socket")},

	"p1 has a private home":           {says("root: stat -c %a %U /home/p1", "750 p1"), says("root: stat -c %a %U /home/p1", "700 root")},
	"p1 keeps running after logout":   {isMissing("var/lib/systemd/linger/p1")},
	"p1 makes private files":          {says("as p1: bash -lc umask", "0022")},
	"p1 has no admin rights":          {works("as p1: sudo -n true")},
	"p1 can't open the admin's files": {works("as p1: ls /home/ubuntu")},
	"p1 sees only its own programs":   {works("in p1: test -e /proc/1"), isRefused("in p1: test -e /proc/self")},
	"systemd tells p1 nothing about programs": {
		works("as p1: busctl call org.freedesktop.systemd1 /org/freedesktop/systemd1 " +
			"org.freedesktop.systemd1.Manager GetUnitProcesses s cron.service"),
		works("as p1: busctl call org.freedesktop.systemd1 /org/freedesktop/systemd1/unit/cron_2eservice " +
			"org.freedesktop.systemd1.Service GetProcesses"),
	},
	"p1's sites open only in p1": {
		opens("root: 10.200.1.2"), opens("in p2: 10.200.1.2"), closes("in p1: localhost"),
	},
	"p1 knows the server's own name":      {isRefused("in p1: getent hosts dev1")},
	"p1 can't ask AWS about the server":   {works("in p1: curl -s -m 3 http://169.254.169.254/")},
	"p1 can't use the server's Tailscale": {works("as p1: tailscale status")},
	"p1 can't use cron, which runs outside its network": {
		isRefused("as p1: crontab -l"), says("as p1: crontab -l", "* * * * * date"),
	},
	"p1 can't hold back the server's updates": {works("as p1: test -r /var/lib/apt/daily_lock")},
	"p1's file account only exchanges shared files": {
		says("root: su -l p1-files -c echo a shell is open", "a shell is open"),
		says("root: su -l p1-files -c echo a shell is open", ""),
	},
	"p1's file account has no other rights": {
		says("root: id -Gn p1-files", "p1-files p1"), works("as p1-files: sudo -n true"),
		works("as p1-files: ls /home/p1"), says("root: passwd -S p1-files", "p1-files P 2026-12-28"),
		isRefused("as p1-files: true"),
	},
	"p1 can't change what is shared": {
		says("root: stat -c %a %U /etc/sleipnr/files/p1.json", "660 root"),
		works("as p1: test -w /etc/sleipnr/files/p1.json"),
	},
	"p1's gatekeeper refuses other repositories": {
		isRefused("in p1: git ls-remote sleipnr::sleipnr/example:.git"),
		says("in p1: git ls-remote sleipnr::sleipnr/example:.git", "abc HEAD"),
	},
	"p1's gatekeeper has no other rights": {
		says("root: id -Gn p1-github", "p1-github sudo"), works("as p1-github: sudo -n true"),
		works("as p1-github: ls /home/p1"), says("root: passwd -S p1-github", "p1-github NP 2026-12-28"),
	},
	"p1 can't read its GitHub keys":         {works("as p1: ls /etc/sleipnr/github/p1")},
	"p1 can't change what was checked":      {works("as p1: ls /var/lib/sleipnr/github/p1")},
	"p1's list of repositories can be read": {has("etc/sleipnr/github/p1/repositories.json", "{")},
	"p1 reaches me/app": {
		isRefused("in p1: env GIT_TERMINAL_PROMPT=0 git ls-remote https://github.com/me/app.git HEAD"),
	},
	"p1 loads no claude.ai connectors": {
		says("as p1: cat /home/p1/.claude/settings.json", `{"hooks": "rex report --agent claude"}`),
		says("as p1: cat /home/p1/.claude/settings.json",
			`{"disableClaudeAiConnectors": false, "hooks": "rex report --agent claude"}`),
		says("as p1: cat /home/p1/.claude/settings.json",
			`{"disableClaudeAiConnectors": "true", "hooks": "rex report --agent claude"}`),
	},
	"p1's Claude reports to Rex": {
		says("as p1: cat /home/p1/.claude/settings.json", `{"disableClaudeAiConnectors": true}`),
	},
	"p1's Rex runs":           {isRefused("session of p1: systemctl --user is-active rex.service")},
	"p1's Rex starts at boot": {isRefused("session of p1: systemctl --user is-enabled rex.service")},
	"p1's Rex admits only its owner": {
		has("proc/101/cmdline", "/usr/bin/rex\x00server\x00run\x00"),
		has("proc/101/cmdline", optionsOfRex+"--tailscale-allow\x00someone\x00"),
		has("proc/101/cmdline", optionsOfRex+"--tailscale-tags=tag:server\x00"),
	},
	"p1's connected apps can be listed": {
		says("session of p1: rex client ls --json", "{}"),
		says("session of p1: rex client ls --json", "["),
		says("session of p1: rex client ls --json", `{"clients": [{"client_id": "a", "connection_state": "connected"}]}`),
	},
	"p1 can't control Rex on Mac": {
		works("session of p1: timeout 15 rex -C a1 do client.scroll.lines count=0"),
		isRefused("session of p1: timeout 15 rex -C a1 do client.scroll.lines count=0"),
	},
	"p1 can't open p2's files":     {works("as p1: ls /home/p2")},
	"p1 can't exchange p2's files": {works("as p1: ls /run/sleipnr-files/p2"), isMissing("run/sleipnr-files/p2/a")},
	"p1 can't ask p2's gatekeeper": {works("as p1: test -w /run/sleipnr-github/p2/gate")},
}

// These break more than one test.
var waysToFailMore = map[string][]wrong{
	"systemd tells p1 nothing about programs": {
		isRefused("root: busctl call org.freedesktop.systemd1 /org/freedesktop/systemd1 " +
			"org.freedesktop.systemd1.Manager GetUnitProcesses s cron.service"),
	},
	"p1 reaches the internet": {
		closes("in p1: pkgs.tailscale.com"),
		says("session of p1: systemctl --user show -p MainPID --value rex.service", "0"),
	},
	"p1 can't ask AWS about the server": {closes("in p1: pkgs.tailscale.com")},
}

func withoutSetting(line string) wrong {
	const key = "root: apt-config dump --format %f=%v%n"
	return func(f *fakeServer) {
		f.answers[key] = answer{said: strings.Replace(f.answers[key].said, line, strings.Replace(line, "=1", "=0", 1)+"x", 1)}
	}
}

func TestAServerOnWhichEverythingIsRightPasses(t *testing.T) {
	lines, err := newFakeServer(t).check()
	if err != nil || len(lines["FAIL"]) > 0 {
		t.Errorf("got %v, %q", err, lines["FAIL"])
	}
	if len(lines["info"]) != 4 {
		t.Errorf("got %q", lines["info"])
	}
}

func TestEveryTestNoticesWhatItIsFor(t *testing.T) {
	for name, all := range waysToFail {
		for number, failed := range failedAfter(t, all) {
			if !slices.Equal(failed, []string{name}) {
				t.Errorf("%s, way %d: got %q", name, number+1, failed)
			}
		}
	}
	for name, all := range waysToFailMore {
		for number, failed := range failedAfter(t, all) {
			if !slices.Contains(failed, name) {
				t.Errorf("%s, way %d: got %q", name, number+1, failed)
			}
		}
	}
}

func failedAfter(t *testing.T, all []wrong) (failed [][]string) {
	t.Helper()
	for _, breakIt := range all {
		f := newFakeServer(t)
		breakIt(f)
		lines, err := f.check()
		if err == nil {
			t.Error("the whole check passed")
		}
		failed = append(failed, lines["FAIL"])
	}
	return failed
}

// A new test in the check needs a way to fail here, or this one says so.
func TestNoTestIsLeftOut(t *testing.T) {
	lines, _ := newFakeServer(t).check()
	for _, name := range lines["ok"] {
		name = strings.ReplaceAll(name, "p2", "p1")
		// The ones between two projects, the other way round.
		name = strings.NewReplacer("open p1", "open p2", "exchange p1", "exchange p2", "ask p1", "ask p2").Replace(name)
		if waysToFail[name] == nil && waysToFailMore[name] == nil {
			t.Errorf("nobody knows whether this one can fail: %s", name)
		}
	}
}

// These are news, so nothing is wrong without them.
var onlyNews = []string{"root: apt list --upgradable", "root: dpkg-query -W -f ${Version}", "root: apt-cache policy"}

func isNews(key string) bool {
	return slices.ContainsFunc(onlyNews, func(one string) bool { return strings.HasPrefix(key, one) })
}

// Each command is missing once. If a test passes without it, it proves nothing.
func TestATestThatCanNotRunFails(t *testing.T) {
	healthy := newFakeServer(t)
	_, err := healthy.check()
	if err != nil {
		t.Fatal(err)
	}
	for _, code := range []int{couldNotRun, brokenBefore, notAllowedToStart, notFound} {
		for key := range healthy.asked {
			f := newFakeServer(t)
			f.answers[key] = answer{code: code}
			lines, _ := f.check()
			if hasFailed := len(lines["FAIL"]) > 0; hasFailed == isNews(key) {
				t.Errorf("without %q, it says %q", key, lines["FAIL"])
			}
		}
	}
	if unused := len(healthy.answers) - len(healthy.asked); unused != 0 {
		t.Errorf("the made-up server has %d answers that nobody asks for", unused)
	}
}

func TestAMissingFileIsNoticed(t *testing.T) {
	mayBeMissing := []string{
		"etc/machine-id",                                         // the updates worked, so nobody asks how old the server is
		"etc/sleipnr/files/p1.json", "etc/sleipnr/files/p2.json", // nothing is shared
	}
	for _, path := range newFakeServer(t).paths() {
		f := newFakeServer(t)
		delete(f.files, path)
		lines, _ := f.check()
		if hasFailed := len(lines["FAIL"]) > 0; hasFailed == slices.Contains(mayBeMissing, path) {
			t.Errorf("without %s, it says %q", path, lines["FAIL"])
		}
	}
}

func TestAProjectWithoutGitHubHasNoRepositories(t *testing.T) {
	f := newFakeServer(t)
	delete(f.files, "etc/sleipnr/github/p1/repositories.json")
	f.write("etc/sleipnr/github/p1/settings.json", "{}")
	lines, err := f.check()
	if err != nil || slices.Contains(lines["ok"], "p1 reaches me/app") || !slices.Contains(lines["ok"], "p2 reaches me/app") {
		t.Errorf("got %v, %q", err, lines)
	}
}

func TestEverySiteIsClosedAgain(t *testing.T) {
	f := newFakeServer(t)
	_, _ = f.check()
	if f.ended != 1+len(theProjects) {
		t.Errorf("%d ended", f.ended)
	}
}

// What the site says comes from a project's program, so it is no port just because it says so.
func TestOnlyANumberIsAPort(t *testing.T) {
	for _, port := range []string{"", "4000; date", "-1", "70000"} {
		f := newFakeServer(t)
		f.port = port
		lines, _ := f.check()
		expected := []string{
			"no project reaches the server's own ports", "p1's sites open only in p1", "p2's sites open only in p2",
		}
		if !slices.Equal(lines["FAIL"], expected) {
			t.Errorf("with %q, it says %q", port, lines["FAIL"])
		}
	}
}

func TestAServerWithoutAnAddressProvesNothing(t *testing.T) {
	for _, said := range []string{"", "10.0.0.5 $(date)"} {
		f := newFakeServer(t)
		says("root: hostname -I", said)(f)
		lines, _ := f.check()
		if !slices.Equal(lines["FAIL"], []string{"no project reaches the server's own ports"}) {
			t.Errorf("with %q, it says %q", said, lines["FAIL"])
		}
	}
}

func TestTheReasonNeverRepeatsWhatAProjectSaid(t *testing.T) {
	f := newFakeServer(t)
	for key := range maps.Clone(f.answers) {
		if !strings.HasPrefix(key, "root: ") {
			f.answers[key] = answer{said: "secret", complained: "secret", code: 9}
		}
	}
	_, err := f.check()
	if err == nil || strings.Contains(err.Error()+f.report, "secret") {
		t.Errorf("got %v, %s", err, f.report)
	}
}
