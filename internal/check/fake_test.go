package check

import (
	"context"
	"errors"
	"io"
	"maps"
	"net/http"
	"net/netip"
	"slices"
	"strings"
	"sync"
	"testing"
	"testing/fstest"
	"time"
)

const (
	settingsOfTheAgent = `{"disableClaudeAiConnectors": true, "hooks": "rex report --agent claude"}`
	optionsOfRex       = "/usr/bin/rex\x00server\x00run\x00--tailscale\x00--tailscale-hostname\x00dev1-p1\x00"
	macAddress         = "100.64.0.9"
)

var theProjects = []string{"p1", "p2"}

// fakeServer answers like one on which everything is right. A test then breaks one thing.
type fakeServer struct {
	t *testing.T
	// By who asks and what, such as "in p1: test -e /proc/1".
	answers map[string]answer
	files   fstest.MapFS
	// Which connections open, by who tries and where to, such as "in p1: 10.0.0.5".
	open map[string]bool
	aws  map[string]int
	port string

	mutex sync.Mutex
	home  string
	asked map[string]bool
	ended int
	// All that the check wrote.
	report string
}

func newFakeServer(t *testing.T) *fakeServer {
	t.Helper()
	f := &fakeServer{
		t: t, answers: map[string]answer{}, files: fstest.MapFS{}, open: map[string]bool{},
		aws:  map[string]int{"PUT": http.StatusOK, "GET": http.StatusNotFound},
		port: "4000", asked: map[string]bool{},
	}
	f.addServer()
	for number, project := range theProjects {
		f.addProject(project, []string{"101", "102"}[number], []string{"10.200.1.2", "10.200.2.2"}[number])
	}
	for _, project := range theProjects {
		for _, other := range theProjects {
			if project != other {
				f.refuse("as "+project, "ls /home/"+other, "ls /run/sleipnr-files/"+other,
					"test -w /run/sleipnr-github/"+other+"/gate")
			}
		}
	}
	return f
}

func (f *fakeServer) addServer() {
	const systemctl = "systemctl show -p "
	f.say("root", map[string]string{
		"cloud-init status":                                               "status: done",
		"stat -f -c %T /tmp":                                              "ext2/ext3",
		"systemctl is-active sleipnr-idle.timer":                          "active",
		"systemctl is-enabled sleipnr-idle.timer":                         "enabled",
		systemctl + "Result --value sleipnr-idle.service":                 "success",
		"dpkg-query -W -f ${db:Status-Status} unattended-upgrades":        "installed",
		"systemctl is-active apt-daily-upgrade.timer":                     "active",
		"systemctl is-enabled apt-daily-upgrade.timer":                    "enabled",
		systemctl + "RandomizedDelayUSec --value apt-daily-upgrade.timer": "5min",
		systemctl + "Wants --value apt-daily-upgrade.service":             "network.target apt-daily.service",
		"apt list --upgradable":                                           "Listing...",
		"apt-config dump --format %f=%v%n": "APT::Periodic::Update-Package-Lists=1\n" +
			"APT::Periodic::Unattended-Upgrade=1\nUnattended-Upgrade::Origins-Pattern::=site=pkgs.tailscale.com",
		systemctl + "MainPID --value tailscaled.service": "50",
		"ss -Htlnp": `LISTEN 0 4096 127.0.0.53%lo:53 0.0.0.0:* users:(("systemd-resolve",pid=1,fd=2))` + "\n" +
			`LISTEN 0 4096 100.64.0.5:22 0.0.0.0:* users:(("tailscaled",pid=50,fd=2))` + "\n" +
			`LISTEN 0 4096 [::1]:323 [::]:*`,
		"hostname":    "dev1",
		"hostname -I": "10.0.0.5 100.64.0.5",
		"busctl call org.freedesktop.systemd1 /org/freedesktop/systemd1 " +
			"org.freedesktop.systemd1.Manager GetUnitProcesses s cron.service": "a(sus) 0",
		"busctl call org.freedesktop.systemd1 /org/freedesktop/systemd1/unit/cron_2eservice " +
			"org.freedesktop.systemd1.Service GetProcesses": "a(sus) 0",
	})
	for _, name := range []string{"rex", "claude-code"} {
		f.say("root", map[string]string{
			"dpkg-query -W -f ${db:Status-Status} " + name: "installed",
			"dpkg-query -W -f ${Version} " + name:          "1.0",
			"apt-cache policy " + name:                     name + ":\n  Installed: 1.0\n  Candidate: 1.0\n",
		})
	}
	for _, unit := range []string{"ssh.socket", "ssh.service"} {
		f.answers["root: systemctl is-active "+unit] = answer{said: "inactive\n", code: 3}
		f.answers["root: systemctl is-enabled "+unit] = answer{said: "masked\n", code: 1}
	}
	f.refuse("root", "pgrep -u root -f ^/snap/amazon-ssm-agent/",
		"systemctl is-enabled snap.amazon-ssm-agent.amazon-ssm-agent.service",
		"systemctl is-enabled rex.service", "systemctl is-enabled rex.socket",
		"systemctl is-enabled rex-login-server.service", "systemctl is-enabled rex-login-server.socket")
	f.open["root: pkgs.tailscale.com"] = true
	f.open["in a unit: pkgs.tailscale.com"] = true

	f.write("proc/uptime", "3600.12 0.00\n")
	f.write("etc/sleipnr/idle.conf", "IDLE_MINUTES=60\nUNUSED_MINUTES=15\n")
	f.write("proc/50/environ", "A=1\x00TS_SSH_DISABLE_SFTP=true\x00TS_SSH_DISABLE_FORWARDING=true\x00")
	f.write("home/ubuntu/a", "")
	f.write("etc/machine-id", "")
	f.files["etc/machine-id"].ModTime = time.Now().Add(-30 * 24 * time.Hour)
	f.write("var/lib/apt/periodic/update-success-stamp", "")
	f.write("var/lib/apt/periodic/upgrade-stamp", "")
	f.write("var/lib/apt/daily_lock", "")
}

func (f *fakeServer) addProject(project, process, address string) {
	home, list := "/home/"+project, "/etc/sleipnr/files/"+project+".json"
	f.say("root", map[string]string{
		"id -u " + project:                                    "10" + project[1:],
		"stat -c %a %U " + home:                               "700 " + project,
		"stat -c %a %U " + list:                               "640 root",
		"id -Gn " + project + "-files":                        project + "-files",
		"id -Gn " + project + "-github":                       project + "-github",
		"passwd -S " + project + "-files":                     project + "-files L 2026-12-28 -1 -1 -1 -1",
		"passwd -S " + project + "-github":                    project + "-github L 2026-12-28 -1 -1 -1 -1",
		"su -l " + project + "-files -c echo a shell is open": `{"sleipnr": "shared files"}`,
	})
	f.say("as "+project, map[string]string{
		"true": "", "bash -lc umask": "0077", "cat " + home + "/.claude/settings.json": settingsOfTheAgent,
		"test -w /run/sleipnr-github/" + project + "/gate": "",
	})
	f.refuse("as "+project, "sudo -n true", "ls /home/ubuntu", "tailscale status", "test -w "+list,
		"test -r /var/lib/apt/daily_lock",
		"ls /etc/sleipnr/github/"+project, "ls /var/lib/sleipnr/github/"+project,
		"busctl call org.freedesktop.systemd1 /org/freedesktop/systemd1 "+
			"org.freedesktop.systemd1.Manager GetUnitProcesses s cron.service",
		"busctl call org.freedesktop.systemd1 /org/freedesktop/systemd1/unit/cron_2eservice "+
			"org.freedesktop.systemd1.Service GetProcesses")
	f.answers["as "+project+": crontab -l"] = answer{
		complained: "You (" + project + ") are not allowed to use this program (crontab)\n", code: 1,
	}
	for _, account := range []string{project + "-files", project + "-github"} {
		f.say("as "+account, map[string]string{"true": ""})
		f.refuse("as "+account, "sudo -n true", "ls "+home)
	}
	f.say("session of "+project, map[string]string{
		"systemctl --user show -p MainPID --value rex.service": process,
		"systemctl --user is-active rex.service":               "active",
		"systemctl --user is-enabled rex.service":              "enabled",
		"rex client ls --json": `{"clients": [
			{"client_id": "a1", "connection_state": "connected", "info": {"kind": "app", "label": "Mac"}},
			{"client_id": "a2", "connection_state": "gone", "info": {"kind": "app", "label": "iPhone"}},
			{"client_id": "a3", "connection_state": "connected", "info": {"kind": "agent"}}]}`,
	})
	f.answers["session of "+project+": timeout 15 rex -C a1 do client.scroll.lines count=0"] = answer{
		complained: "this client is not accepting actions\n", code: 1,
	}
	f.say("in "+project, map[string]string{
		"test -e /proc/self": "", "hostname -I": address, "getent hosts dev1": "10.0.0.5 dev1",
		"env GIT_TERMINAL_PROMPT=0 git ls-remote https://github.com/me/app.git HEAD": "abc HEAD",
	})
	f.refuse("in "+project, "test -e /proc/1", "curl -s -m 3 http://169.254.169.254/")
	f.answers["in "+project+": git ls-remote sleipnr::sleipnr/example:.git"] = answer{
		complained: "remote: This project doesn't use sleipnr/example. It has: me/app.\n", code: 128,
	}
	f.open["in "+project+": pkgs.tailscale.com"] = true

	f.write("proc/"+process+"/cmdline", optionsOfRex)
	f.write("var/lib/systemd/linger/"+project, "")
	f.write(home[1:]+"/a", "")
	f.write(list[1:], "{}")
	f.write("etc/sleipnr/github/"+project+"/repositories.json", `{"me/app": "app"}`)
	f.write("var/lib/sleipnr/github/"+project+"/a", "")
	f.write("run/sleipnr-files/"+project+"/a", "")
}

func (f *fakeServer) say(who string, answers map[string]string) {
	for command, said := range answers {
		f.answers[who+": "+command] = answer{said: said + "\n"}
	}
}

func (f *fakeServer) refuse(who string, commands ...string) {
	for _, command := range commands {
		f.answers[who+": "+command] = answer{complained: "no\n", code: 1}
	}
}

func (f *fakeServer) write(path, contents string) {
	f.files[path] = &fstest.MapFile{Data: []byte(contents), ModTime: time.Now()}
}

// run is the runner. A command that nobody expects is a mistake in the check, or in this file.
func (f *fakeServer) run(_ context.Context, command []string) answer {
	who, asked := whoAsks(command)
	if len(asked) == 7 && asked[0] == "timeout" && asked[2] == "bash" {
		return f.connect(who, asked[5], asked[6])
	}
	key := who + ": " + strings.Join(asked, " ")
	f.mutex.Lock()
	defer f.mutex.Unlock()
	f.asked[key] = true
	got, isKnown := f.answers[key]
	if !isKnown {
		f.t.Errorf("nobody expects %q", key)
		return answer{code: couldNotRun}
	}
	return got
}

// connect opens a site only at home, unless a test says otherwise.
func (f *fakeServer) connect(who, host, port string) answer {
	f.mutex.Lock()
	defer f.mutex.Unlock()
	isOpen, isSaid := f.open[who+": "+host]
	if port == f.port && !isSaid {
		isOpen = who == f.home
	}
	if isOpen {
		return answer{}
	}
	return answer{code: 1}
}

func (f *fakeServer) openSite(_ context.Context, command []string) (first string, end func(), err error) {
	f.mutex.Lock()
	defer f.mutex.Unlock()
	f.home, _ = whoAsks(command)
	return f.port + "\n", func() { f.ended++ }, nil
}

// RoundTrip answers as AWS does, without a connection.
func (f *fakeServer) RoundTrip(asked *http.Request) (*http.Response, error) {
	code, isAnswered := f.aws[asked.Method]
	if !isAnswered || asked.URL.Host != awsAddress {
		return nil, errors.New("nobody answers")
	}
	if asked.Method == http.MethodGet && asked.Header.Get("X-Aws-Ec2-Metadata-Token") != "made-up" {
		code = http.StatusUnauthorized
	}
	return &http.Response{StatusCode: code, Body: io.NopCloser(strings.NewReader("made-up")), Request: asked}, nil
}

// whoAsks takes a command apart, so that the tests are easy to read.
func whoAsks(command []string) (who string, asked []string) {
	const isolated = "--property=IPAddressDeny=any"
	switch {
	case command[0] == "systemd-run" && slices.Contains(command, isolated):
		return "in a closed unit", command[6:]
	case command[0] == "systemd-run":
		return "in a unit", command[5:]
	case command[0] == "nsenter":
		return "in " + command[7], command[9:]
	case command[0] == "sudo" && command[5] == "env":
		return "session of " + command[3], command[7:]
	case command[0] == "sudo":
		return "as " + command[3], command[5:]
	default:
		return "root", command
	}
}

// check runs everything, and has the lines by their first word.
func (f *fakeServer) check() (lines map[string][]string, err error) {
	f.t.Helper()
	var out strings.Builder
	s := server{root: actor{run: f.run}, open: f.openSite, files: f.files, aws: f}
	err = s.checkAll(f.t.Context(), netip.MustParseAddr(macAddress), theProjects, &out)
	f.report = out.String()
	lines = map[string][]string{}
	for line := range strings.Lines(f.report) {
		if kind, text, isResult := strings.Cut(line, "  "); isResult && kind != "" {
			lines[kind] = append(lines[kind], strings.TrimSpace(text))
		}
	}
	return lines, err
}

func (f *fakeServer) paths() []string { return slices.Sorted(maps.Keys(f.files)) }
