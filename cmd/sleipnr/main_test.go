package main

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// useTailscale puts this script in the place of the real one.
func useTailscale(t *testing.T, script string) {
	t.Helper()
	folder := t.TempDir()
	write(t, filepath.Join(folder, "tailscale"), "#!/bin/sh\n"+script)
	t.Setenv("PATH", folder+":/usr/bin:/bin")
}

func write(t *testing.T, path, text string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(text), 0o700); err != nil {
		t.Fatal(err)
	}
}

// What every config has.
const start = `{"name": "dev1", "region": "eu-north-1", "admin_profile": "admin", `

func TestWrongWordsShowHowItIsUsed(t *testing.T) {
	useTailscale(t, "echo asked >&2; exit 1")
	for _, arguments := range [][]string{
		nil,
		{"files"},
		{"files", "once", "a.json"},
		{"files", "sometimes", "a.json", "p1"},
		{"other", "once", "a.json", "p1"},
		{"files", "once", "a.json", "p1", "more"},
		{"files", "sometimes"},
		{"files", "once", "-other", "a.json", "p1"},
		{"files", "allow-full-keys", "a.json", "p1"},
		{"wake"},
		{"wake", "now"},
		{"wake", "sometimes", "a.json"},
		{"wake", "now", "a.json", "more"},
		{"tailnet", "show"},
		{"tailnet", "sometimes", "a.json"},
	} {
		var says, problems strings.Builder
		if code := run(t.Context(), arguments, &says, &problems); code != wrongUse || !strings.Contains(problems.String(), "Ctrl-C") {
			t.Errorf("%q: got %d, %q", arguments, code, problems.String())
		}
	}
}

func TestAProblemIsTold(t *testing.T) {
	useTailscale(t, "exit 1")
	for _, how := range []string{"once", "compare"} {
		var says, problems strings.Builder
		code := run(t.Context(), []string{"files", how, "private/dev1.json", "p1"}, &says, &problems)
		if code != failed || !strings.HasPrefix(problems.String(), "tailscale is not running") || says.Len() > 0 {
			t.Errorf("%s: got %d, %q and %q", how, code, problems.String(), says.String())
		}
	}
}

// useServer puts one in the place of the real one that says this about its folders.
func useServer(t *testing.T, folders string) (config string) {
	t.Helper()
	useTailscale(t, `echo '{"BackendState": "Running", "Peer": {"1": {"DNSName": "dev1.example.ts.net.", `+
		`"Online": true, "TailscaleIPs": ["100.64.0.1"], "Tags": ["tag:server"], "sshHostKeys": ["ssh-ed25519 AAAA"]}}}'`)
	bin, _, _ := strings.Cut(os.Getenv("PATH"), ":")
	write(t, filepath.Join(bin, "ssh"), "#!/bin/sh\necho '{\"sleipnr\": \"shared files\"}'\nread -r line\necho '{\"folders\": "+folders+"}'\n")
	home := t.TempDir()
	if err := os.Mkdir(filepath.Join(home, "app"), 0o700); err != nil {
		t.Fatal(err)
	}
	config = filepath.Join(home, "dev1.json")
	write(t, config, start+`"projects": ["p1"], "sources": {"p1": [`+
		`{"place": "`+home+`/app", "shared_files": ["list"]}, {"place": "`+home+`/other", "shared_files": ["list"]}]}}`)
	return config
}

const appOnTheServer = `{"app": {"id": "1", "to_server": [], "both_ways": ["list"], "files": {}, "missing": [], "links": ["list"], "left_out": {}}}`

func TestThePersonReadsWhatWorkedAndWhatDidNot(t *testing.T) {
	var says, problems strings.Builder
	code := run(t.Context(), []string{"files", "once", useServer(t, appOnTheServer), "p1"}, &says, &problems)
	expected := `app: list isn't synced: it is a link on the server.
app: 0 files are the same on both sides
     list isn't synced: it is a link on the server
`
	if code != failed || says.String() != expected || problems.String() != "other isn't on the server yet\n" {
		t.Errorf("got %d, %q and %q", code, says.String(), problems.String())
	}
}

func TestTheWizardGetsTheSameAsJSON(t *testing.T) {
	const folders = `"folders":[{"name":"app","different":0,"refused":{"list":"it is a link on the server"},` +
		`"text":"0 files are the same on both sides\n     list isn't synced: it is a link on the server"}]}`
	for command, news := range map[string]string{"once": `"app: list isn't synced: it is a link on the server."`, "compare": ""} {
		var says, problems strings.Builder
		arguments := []string{"files", command, "-json", useServer(t, appOnTheServer), "p1"}
		code := run(t.Context(), arguments, &says, &problems)
		if code != failed || says.String() != `{"news":[`+news+`],`+folders || problems.String() != "other isn't on the server yet\n" {
			t.Errorf("%s: got %d, %q and %q", command, code, says.String(), problems.String())
		}
	}
}

func TestThePersonDecidesAboutTheMemory(t *testing.T) {
	useTailscale(t, "exit 1")
	config := filepath.Join(t.TempDir(), "dev1.json")
	write(t, config, start+`"projects": ["p1"], "sources": {"p1": [{"place": "/app", "private_files": [".env"]}]}}`)
	memory := filepath.Join(filepath.Dir(config), "shared/dev1/p1/app/last-sync.json")
	if err := os.MkdirAll(filepath.Dir(memory), 0o700); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		command, goes, stays string
		more                 []string
	}{
		{"start-over", "the folder", "limited", nil},
		{"allow-full-keys", "limited", "the folder", []string{"app"}},
	} {
		write(t, memory, `{"folder_id": "the folder", "stand_ins": ["limited"]}`)
		var says, problems strings.Builder
		code := run(t.Context(), append([]string{"files", test.command, config, "p1"}, test.more...), &says, &problems)
		text, err := os.ReadFile(memory)
		if err != nil || code != 0 || strings.Contains(string(text), test.goes) || !strings.Contains(string(text), test.stays) {
			t.Errorf("%s: got %d, %q and %s", test.command, code, problems.String(), text)
		}
	}
}

// The config is the first thing that each of them reads, so none gets as far as the real Keychain, or
// starts a program on this Mac.
func TestWhatChangesThisMacNeedsAConfig(t *testing.T) {
	config := filepath.Join(t.TempDir(), "dev1.json")
	commands := [][]string{{"files", "start", config, "p1"}, {"files", "stop", config, "p1"}, {"files", "background", config, "p1"}}
	for command := range wakeCommands {
		commands = append(commands, []string{"wake", command, config})
	}
	for _, command := range []string{"show", "plan", "apply"} {
		commands = append(commands, []string{"tailnet", command, config})
	}
	for _, words := range commands {
		var says, problems strings.Builder
		code := run(t.Context(), words, &says, &problems)
		if code != failed || !strings.Contains(problems.String(), "no such file") || says.Len() > 0 {
			t.Errorf("%s: got %d, %q and %q", words[1], code, problems.String(), says.String())
		}
	}
}

func TestOnlyAProjectOfThisServerCanSyncInTheBackground(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	config := filepath.Join(t.TempDir(), "dev1.json")
	write(t, config, start+`"projects": ["p1"]}`)
	for project, expected := range map[string]string{"p1": `{"answer":"absent"}`, "p2": "there is no project p2\n"} {
		var says, problems strings.Builder
		run(t.Context(), []string{"files", "background", config, project}, &says, &problems)
		if got := says.String() + problems.String(); got != expected {
			t.Errorf("%s: got %q", project, got)
		}
	}
}

func TestTheBackgroundProgramEndsWithoutAProblem(t *testing.T) {
	useTailscale(t, "exit 1")
	ctx, stop := context.WithCancel(t.Context())
	stop()
	var says, problems strings.Builder
	if code := run(ctx, []string{"files", "watch", "private/dev1.json", "p1"}, &says, &problems); code != 0 || problems.Len() > 0 {
		t.Errorf("got %d, %q", code, problems.String())
	}
}
